"""App settings, read once from environment variables (and a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent

# A local .env is optional; on Render the values come from the service's env vars.
load_dotenv(ROOT_DIR / ".env")


def _str(name: str, default: str) -> str:
    value = os.getenv(name, "").strip()
    return value or default


def _int(name: str, default: int) -> int:
    value = os.getenv(name, "").strip()
    return int(value) if value else default


def _float(name: str, default: float) -> float:
    value = os.getenv(name, "").strip()
    return float(value) if value else default


@dataclass(frozen=True)
class Settings:
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_reasoning_effort: str = "low"
    groq_timeout_seconds: float = 30.0

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: Path = ROOT_DIR / ".model_cache"

    max_upload_mb: int = 10
    max_pages: int = 100
    max_docs_per_session: int = 5
    max_question_chars: int = 1000

    chunk_size: int = 900
    chunk_overlap: int = 150
    top_k: int = 4
    min_relevance: float = 0.48
    # Summary-style questions (see app/intent.py).
    summary_top_k: int = 8
    summary_min_relevance: float = 0.30
    summary_topic_min_relevance: float = 0.60

    session_ttl_minutes: int = 30
    max_sessions: int = 100
    rate_limit_per_minute: int = 20

    def __post_init__(self) -> None:
        if self.chunk_size < 200:
            raise ValueError("CHUNK_SIZE must be at least 200 characters")
        if not 0 <= self.chunk_overlap < self.chunk_size // 2:
            raise ValueError("CHUNK_OVERLAP must be between 0 and half of CHUNK_SIZE")
        if self.groq_reasoning_effort not in {"low", "medium", "high"}:
            raise ValueError("GROQ_REASONING_EFFORT must be low, medium or high")

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


def load_settings() -> Settings:
    cache_dir = Path(_str("EMBEDDING_CACHE_DIR", ".model_cache"))
    if not cache_dir.is_absolute():
        cache_dir = ROOT_DIR / cache_dir

    return Settings(
        groq_api_key=_str("GROQ_API_KEY", ""),
        groq_model=_str("GROQ_MODEL", Settings.groq_model),
        groq_reasoning_effort=_str("GROQ_REASONING_EFFORT", Settings.groq_reasoning_effort),
        groq_timeout_seconds=_float("GROQ_TIMEOUT_SECONDS", Settings.groq_timeout_seconds),
        embedding_model=_str("EMBEDDING_MODEL", Settings.embedding_model),
        embedding_cache_dir=cache_dir,
        max_upload_mb=_int("MAX_UPLOAD_MB", Settings.max_upload_mb),
        max_pages=_int("MAX_PAGES", Settings.max_pages),
        max_docs_per_session=_int("MAX_DOCS_PER_SESSION", Settings.max_docs_per_session),
        chunk_size=_int("CHUNK_SIZE", Settings.chunk_size),
        chunk_overlap=_int("CHUNK_OVERLAP", Settings.chunk_overlap),
        top_k=_int("TOP_K", Settings.top_k),
        min_relevance=_float("MIN_RELEVANCE", Settings.min_relevance),
        summary_top_k=_int("SUMMARY_TOP_K", Settings.summary_top_k),
        summary_min_relevance=_float("SUMMARY_MIN_RELEVANCE", Settings.summary_min_relevance),
        summary_topic_min_relevance=_float(
            "SUMMARY_TOPIC_MIN_RELEVANCE", Settings.summary_topic_min_relevance
        ),
        session_ttl_minutes=_int("SESSION_TTL_MINUTES", Settings.session_ttl_minutes),
        max_sessions=_int("MAX_SESSIONS", Settings.max_sessions),
        rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", Settings.rate_limit_per_minute),
    )
