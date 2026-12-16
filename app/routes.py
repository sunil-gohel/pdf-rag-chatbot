"""HTTP API. The browser talks only to these endpoints."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Iterator
from dataclasses import asdict

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .config import Settings
from .pdf_loader import PDFError
from .rag import answer_events, index_pdf
from .rate_limit import client_ip
from .sessions import Session

log = logging.getLogger(__name__)
router = APIRouter()


class AskBody(BaseModel):
    question: str


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _session_id(request: Request) -> str:
    return request.state.session_id


def _documents(session: Session | None) -> list[dict]:
    return [asdict(d) for d in session.documents] if session else []


def rate_limited(request: Request) -> None:
    wait = request.app.state.limiter.check(client_ip(request))
    if wait:
        raise HTTPException(
            status_code=429,
            detail="You're sending requests too quickly. Please wait a moment and try again.",
            headers={"Retry-After": str(math.ceil(wait))},
        )


def _clean_filename(raw: str | None) -> str:
    name = (raw or "document.pdf").replace("\\", "/").rsplit("/", 1)[-1].strip()
    return name[:120] or "document.pdf"


@router.get("/health")
def health(request: Request) -> dict:
    state = request.app.state
    return {
        "status": "ok",
        "embedding_model_loaded": state.embedder is not None,
        "llm_configured": state.chat is not None,
        "active_sessions": len(state.sessions),
    }


@router.get("/api/session")
def get_session(request: Request) -> dict:
    """What this browser has uploaded, plus the real limits for the UI to show."""
    settings = _settings(request)
    session = request.app.state.sessions.get(_session_id(request))
    return {
        "documents": _documents(session),
        "limits": {
            "max_upload_mb": settings.max_upload_mb,
            "max_pages": settings.max_pages,
            "max_documents": settings.max_docs_per_session,
            "session_ttl_minutes": settings.session_ttl_minutes,
        },
        "llm_configured": request.app.state.chat is not None,
    }


@router.post("/api/documents", dependencies=[Depends(rate_limited)])
def upload_document(request: Request, file: UploadFile = File(...)) -> dict:
    settings = _settings(request)
    name = _clean_filename(file.filename)
    try:
        if not name.lower().endswith(".pdf"):
            raise HTTPException(400, "Only PDF files are supported.")

        session = request.app.state.sessions.get_or_create(_session_id(request))
        if len(session.documents) >= settings.max_docs_per_session:
            raise HTTPException(
                400,
                f"You can add up to {settings.max_docs_per_session} PDFs. Clear documents to add more.",
            )
        if any(d.name == name for d in session.documents):
            raise HTTPException(409, f"“{name}” is already added.")

        data = file.file.read(settings.max_upload_bytes + 1)
    finally:
        # The upload is only ever held in memory or a temp file; drop it now.
        file.file.close()

    if len(data) > settings.max_upload_bytes:
        raise HTTPException(413, f"This file is larger than {settings.max_upload_mb} MB.")
    if not data:
        raise HTTPException(400, "This file is empty.")

    try:
        info = index_pdf(session, request.app.state.embedder, settings, name, data)
    except PDFError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        del data

    log.info("Indexed %d pages / %d chunks", info.pages, info.chunks)
    return {"document": asdict(info), "documents": _documents(session)}


@router.delete("/api/documents")
def clear_documents(request: Request) -> dict:
    """Forget this browser's documents. Other sessions aren't affected."""
    request.app.state.sessions.clear(_session_id(request))
    return {"documents": []}


@router.post("/api/ask", dependencies=[Depends(rate_limited)])
def ask(body: AskBody, request: Request) -> StreamingResponse:
    settings = _settings(request)
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "Please type a question.")
    if len(question) > settings.max_question_chars:
        raise HTTPException(400, f"Questions can be up to {settings.max_question_chars} characters.")

    session = request.app.state.sessions.get(_session_id(request))
    if session is None or not session.documents:
        raise HTTPException(400, "Upload a PDF first, then ask about it.")

    events = answer_events(
        session, request.app.state.embedder, request.app.state.chat, settings, question
    )

    def ndjson() -> Iterator[str]:
        try:
            for event in events:
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except Exception:
            log.exception("Answer failed")
            yield json.dumps({"type": "error", "message": "Something went wrong. Please try again."}) + "\n"

    return StreamingResponse(
        ndjson(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
