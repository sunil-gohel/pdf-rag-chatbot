"""The RAG pipeline: index a PDF into a session, then answer questions from it."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import numpy as np

from .chunker import Chunk, chunk_pages
from .config import Settings
from .embeddings import Embedder
from .intent import plan_query
from .llm import NOT_FOUND, SYSTEM_PROMPT, ChatModel, LLMError, build_user_message
from .pdf_loader import PDFError, load_pdf
from .sessions import DocumentInfo, Session
from .vector_store import SearchHit

# Chunks embedded per step; each step reports progress to the browser.
EMBED_BATCH = 32

NO_ANSWER_MESSAGE = "I couldn't find this in your documents. Try rephrasing, or ask about something the PDF covers."
NOT_CONFIGURED_MESSAGE = "The server has no AI key set up yet, so it can't answer questions."

# A citation like [2]. gpt-oss sometimes writes 【2】 or 【2†L4-L9】 instead,
# so both bracket styles (and an optional †suffix) count.
_CITATION = re.compile(r"[\[【](\d{1,3})(?:†[^\]】\n]*)?[\]】]")
_FULLWIDTH_CITATION = re.compile(r"【(\d{1,3})(?:†[^】\n]*)?】")
_MAX_HELD_CITATION = 24  # longest unfinished 【… we wait on before giving up


class CitationNormalizer:
    """Rewrites 【n】 citations to [n] in a token stream.

    A citation can be split across tokens ("【", "1", "】"), so an unfinished
    one at the end of the text is held back until the next token completes it.
    """

    def __init__(self) -> None:
        self._pending = ""

    def feed(self, token: str) -> str:
        text = _FULLWIDTH_CITATION.sub(r"[\1]", self._pending + token)
        start = text.rfind("【")
        if start != -1 and "】" not in text[start:] and len(text) - start <= _MAX_HELD_CITATION:
            self._pending = text[start:]
            return text[:start]
        self._pending = ""
        return text

    def flush(self) -> str:
        text, self._pending = self._pending, ""
        return text


def normalize_citations(tokens: Iterator[str]) -> Iterator[str]:
    normalizer = CitationNormalizer()
    for token in tokens:
        out = normalizer.feed(token)
        if out:
            yield out
    tail = normalizer.flush()
    if tail:
        yield tail


@dataclass(frozen=True)
class ParsedPDF:
    doc_id: str
    name: str
    pages: int
    chunks: list[Chunk]


def parse_pdf(settings: Settings, filename: str, data: bytes) -> ParsedPDF:
    """Read pages and split them into chunks. Raises PDFError with a user-facing message."""
    pages = load_pdf(data, settings.max_pages)
    doc_id = uuid.uuid4().hex[:12]
    chunks = chunk_pages(pages, doc_id, filename, settings.chunk_size, settings.chunk_overlap)
    return ParsedPDF(doc_id=doc_id, name=filename, pages=len(pages), chunks=chunks)


def add_document_steps(
    session: Session, embedder: Embedder, settings: Settings, parsed: ParsedPDF
) -> Iterator[dict[str, Any]]:
    """Embed the chunks in batches, then add them to the session's own index.

    Yields {"type": "progress", "done", "total"} after each batch and finally
    {"type": "indexed", "document": DocumentInfo}. Raises PDFError if the
    session filled up in the meantime.
    """
    texts = [c.text for c in parsed.chunks]
    total = len(texts)
    parts: list[np.ndarray] = []
    for start in range(0, total, EMBED_BATCH):
        parts.append(embedder.embed_passages(texts[start : start + EMBED_BATCH]))
        yield {"type": "progress", "done": min(start + EMBED_BATCH, total), "total": total}
    vectors = np.vstack(parts) if parts else np.zeros((0, embedder.dim), dtype=np.float32)
    info = DocumentInfo(id=parsed.doc_id, name=parsed.name, pages=parsed.pages, chunks=total)

    with session.lock:
        # Checked again here in case two uploads raced each other.
        if len(session.documents) >= settings.max_docs_per_session:
            raise PDFError(f"You can add up to {settings.max_docs_per_session} PDFs. Clear documents to add more.")
        session.store.add(parsed.chunks, vectors)
        session.documents.append(info)
    yield {"type": "indexed", "document": info}


def add_document(session: Session, embedder: Embedder, settings: Settings, parsed: ParsedPDF) -> DocumentInfo:
    for step in add_document_steps(session, embedder, settings, parsed):
        if step["type"] == "indexed":
            return step["document"]
    raise RuntimeError("indexing finished without a document")  # pragma: no cover


def index_pdf(
    session: Session, embedder: Embedder, settings: Settings, filename: str, data: bytes
) -> DocumentInfo:
    """Parse, chunk and embed one PDF in one go (used by the eval and scripts)."""
    return add_document(session, embedder, settings, parse_pdf(settings, filename, data))


def excerpt(text: str, limit: int = 240) -> str:
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit)
    return text[: cut if cut > limit // 2 else limit].rstrip(" ,;:") + "…"


def retrieve(session: Session, embedder: Embedder, settings: Settings, question: str) -> list[SearchHit]:
    """Chunks to answer from, or [] when the documents don't cover the question.

    Ordinary questions: top-k chunks above the relevance floor.
    Summary questions get wider retrieval; see app/intent.py for why.
    """
    plan = plan_query(question)

    if plan.kind == "question":
        query = embedder.embed_query(question)
        with session.lock:
            hits = session.store.search(query, settings.top_k)
        return [h for h in hits if h.score >= settings.min_relevance]

    if plan.kind == "topic_summary":
        # Gate on the subject alone: "summarize the history of France" must
        # not pass just because "summarize" matches every document.
        query = embedder.embed_query(plan.topic)
        with session.lock:
            hits = session.store.search(query, settings.summary_top_k)
        if not hits or hits[0].score < settings.summary_topic_min_relevance:
            return []
        return _reading_order(session, [h for h in hits if h.score >= settings.summary_min_relevance])

    # Overview of the whole document: more chunks, plus each PDF's opening.
    query = embedder.embed_query(question)
    with session.lock:
        hits = session.store.search(query, settings.summary_top_k)
        openings = session.store.first_chunk_hits(query)
    if not hits or hits[0].score < settings.summary_min_relevance:
        return []
    picked: list[SearchHit] = []
    seen: set[tuple[str, int, str]] = set()
    for hit in openings + [h for h in hits if h.score >= settings.summary_min_relevance]:
        key = (hit.chunk.doc_id, hit.chunk.page, hit.chunk.text)
        if key not in seen and len(picked) < settings.summary_top_k:
            seen.add(key)
            picked.append(hit)
    return _reading_order(session, picked)


def _reading_order(session: Session, hits: list[SearchHit]) -> list[SearchHit]:
    """Sort by document upload order, then page, so a summary reads front to back."""
    rank = {d.id: i for i, d in enumerate(session.documents)}
    return sorted(hits, key=lambda h: (rank.get(h.chunk.doc_id, 0), h.chunk.page))


def answer_events(
    session: Session,
    embedder: Embedder,
    chat: ChatModel | None,
    settings: Settings,
    question: str,
) -> Iterator[dict[str, Any]]:
    """Yield the events the browser renders: tokens, then sources, then done.

    Other possible events: no_answer (nothing relevant / model said so) and
    error (with a message that is safe to show).
    """
    hits = retrieve(session, embedder, settings, question)
    if not hits:
        yield {"type": "no_answer", "message": NO_ANSWER_MESSAGE}
        return
    if chat is None:
        yield {"type": "error", "message": NOT_CONFIGURED_MESSAGE}
        return

    user_message = build_user_message(question, hits)
    answer: list[str] = []
    # Hold back the start of the reply until we know it isn't the NOT_FOUND marker.
    held = ""
    deciding = True

    try:
        for token in normalize_citations(chat.stream(SYSTEM_PROMPT, user_message)):
            if not deciding:
                answer.append(token)
                yield {"type": "token", "text": token}
                continue
            held += token
            start = held.lstrip()
            if NOT_FOUND.startswith(start) or start.startswith(NOT_FOUND):
                continue
            deciding = False
            answer.append(held)
            yield {"type": "token", "text": held}
    except LLMError as exc:
        yield {"type": "error", "message": str(exc)}
        return

    if deciding:
        yield {"type": "no_answer", "message": NO_ANSWER_MESSAGE}
        return

    text = "".join(answer)
    cited = sorted({int(n) for n in _CITATION.findall(text) if 1 <= int(n) <= len(hits)})
    numbers = cited or list(range(1, len(hits) + 1))
    yield {
        "type": "sources",
        "sources": [
            {
                "n": n,
                "doc": hits[n - 1].chunk.doc_name,
                "page": hits[n - 1].chunk.page,
                "excerpt": excerpt(hits[n - 1].chunk.text),
                "score": round(hits[n - 1].score, 3),
            }
            for n in numbers
        ],
    }
    yield {"type": "done"}
