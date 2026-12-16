"""Shared test helpers: PDF builders, a fast fake embedder and a fake chat model."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import numpy as np
import pytest
from fpdf import FPDF

from app.config import Settings
from app.embeddings import normalize

SAMPLE_PDF = Path(__file__).resolve().parent.parent / "eval" / "sample.pdf"


def make_pdf(pages: list[str]) -> bytes:
    """A real text PDF with one string per page."""
    pdf = FPDF()
    pdf.set_font("Helvetica", size=12)
    for text in pages:
        pdf.add_page()
        pdf.multi_cell(0, 7, text)
    return bytes(pdf.output())


def make_image_only_pdf(pages: int = 2) -> bytes:
    """A PDF with drawings but no text layer, like a scanned document."""
    pdf = FPDF()
    for _ in range(pages):
        pdf.add_page()
        pdf.rect(20, 20, 100, 60, style="F")
    return bytes(pdf.output())


class FakeEmbedder:
    """Hashes words into a fixed-size vector: fast, deterministic, no model download.

    Texts that share words get similar vectors, which is enough to test the plumbing.
    """

    dim = 256

    def _one(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dim
            vec[bucket] += 1.0
        return vec

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return normalize(np.vstack([self._one(t) for t in texts]))

    def embed_query(self, text: str) -> np.ndarray:
        return normalize(self._one(text))


class FakeChat:
    """Replays a fixed list of tokens and records what it was asked."""

    def __init__(self, tokens: list[str] | None = None, error: Exception | None = None) -> None:
        self.tokens = tokens if tokens is not None else ["Dinner is at 7 pm ", "[1]."]
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def stream(self, system: str, user: str):
        self.calls.append((system, user))
        yield from self.tokens
        if self.error:
            raise self.error


def make_settings(**overrides) -> Settings:
    defaults = dict(
        groq_api_key="",
        max_upload_mb=2,
        max_pages=10,
        max_docs_per_session=3,
        chunk_size=300,
        chunk_overlap=50,
        top_k=3,
        min_relevance=0.0,
        rate_limit_per_minute=1000,
    )
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.fixture
def fake_embedder() -> FakeEmbedder:
    return FakeEmbedder()
