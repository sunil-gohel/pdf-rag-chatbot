"""FastAPI app: API routes plus the static frontend, served from one process.

Run with ONE worker (sessions live in this process's memory):
    uvicorn app.main:app --workers 1
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from .assets import NO_CACHE, file_versions, render_index, static_cache_control
from .config import Settings, load_settings
from .embeddings import Embedder, FastEmbedder
from .llm import ChatModel, GroqChat
from .rate_limit import RateLimiter
from .routes import router
from .sessions import SessionManager, is_valid_session_id, new_session_id

STATIC_DIR = Path(__file__).parent / "static"
SESSION_COOKIE = "pdfchat_session"
CLEANUP_INTERVAL_SECONDS = 60

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)

_NOT_PASSED = object()


class StaticGZip:
    """Gzip only /static/ files (the JS, CSS and the PDF viewer library).

    API responses are left alone on purpose: compressing the NDJSON answer
    stream can make it arrive in bursts instead of word by word.
    """

    def __init__(self, app: ASGIApp, minimum_size: int = 1024) -> None:
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/static/"):
            await self.gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)


def create_app(
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    chat: ChatModel | None | object = _NOT_PASSED,
) -> FastAPI:
    """Build the app. Tests pass a fake embedder and chat model."""
    settings = settings or load_settings()

    if chat is _NOT_PASSED:
        chat = (
            GroqChat(
                settings.groq_api_key,
                settings.groq_model,
                settings.groq_reasoning_effort,
                settings.groq_timeout_seconds,
            )
            if settings.groq_api_key
            else None
        )
        if chat is None:
            log.warning("GROQ_API_KEY is not set: questions will get a 'not configured' message")

    async def janitor(app: FastAPI) -> None:
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)
            removed = app.state.sessions.cleanup_expired()
            app.state.limiter.cleanup()
            if removed:
                log.info("Removed %d idle session(s)", removed)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Load the embedding model before taking traffic, not on the first request.
        if app.state.embedder is None:
            app.state.embedder = await run_in_threadpool(
                FastEmbedder, settings.embedding_model, settings.embedding_cache_dir
            )
        app.state.sessions = SessionManager(
            dim=app.state.embedder.dim,
            ttl_seconds=settings.session_ttl_minutes * 60,
            max_sessions=settings.max_sessions,
        )
        task = asyncio.create_task(janitor(app))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="PDF RAG Chatbot", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.embedder = embedder
    app.state.chat = chat
    app.state.limiter = RateLimiter(settings.rate_limit_per_minute)

    max_body = settings.max_upload_bytes + 64 * 1024  # file plus multipart overhead

    # Hash the frontend files once at startup; a deploy restarts the app.
    asset_versions = file_versions(STATIC_DIR)
    index_html = render_index((STATIC_DIR / "index.html").read_text(encoding="utf-8"), asset_versions)

    @app.middleware("http")
    async def session_and_limits(request: Request, call_next):
        # Refuse oversized uploads before reading the body.
        length = request.headers.get("content-length")
        if request.url.path == "/api/documents" and length and length.isdigit() and int(length) > max_body:
            return JSONResponse(
                {"detail": f"This file is larger than {settings.max_upload_mb} MB."}, status_code=413
            )

        session_id = request.cookies.get(SESSION_COOKIE)
        is_new = not is_valid_session_id(session_id)
        if is_new:
            session_id = new_session_id()
        request.state.session_id = session_id

        response = await call_next(request)
        if is_new:
            https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
            # No max-age: the cookie ends when the browser session ends.
            response.set_cookie(
                SESSION_COOKIE, session_id, httponly=True, samesite="lax", secure=https
            )
        path = request.url.path
        if path.startswith("/static/") and response.status_code in (200, 304):
            response.headers["Cache-Control"] = static_cache_control(
                path.removeprefix("/static/"), request.query_params.get("v"), asset_versions
            )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    app.include_router(router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.add_middleware(StaticGZip)

    @app.get("/", include_in_schema=False)
    def index() -> HTMLResponse:
        # The browser re-checks the page on every visit, so it always sees the
        # latest asset versions.
        return HTMLResponse(index_html, headers={"Cache-Control": NO_CACHE})

    return app


app = create_app()
