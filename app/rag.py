"""The RAG pipeline: index a PDF into a session, then answer questions from it."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from typing import Any

from .chunker import chunk_pages
from .config import Settings
from .embeddings import Embedder
from .llm import NOT_FOUND, SYSTEM_PROMPT, ChatModel, LLMError, build_user_message
from .pdf_loader import PDFError, load_pdf
from .sessions import DocumentInfo, Session
from .vector_store import SearchHit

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


def index_pdf(
    session: Session, embedder: Embedder, settings: Settings, filename: str, data: bytes
) -> DocumentInfo:
    """Parse, chunk and embed one PDF, then add it to the session's own index."""
    pages = load_pdf(data, settings.max_pages)
    doc_id = uuid.uuid4().hex[:12]
    chunks = chunk_pages(pages, doc_id, filename, settings.chunk_size, settings.chunk_overlap)
    vectors = embedder.embed_passages([c.text for c in chunks])
    info = DocumentInfo(id=doc_id, name=filename, pages=len(pages), chunks=len(chunks))

    with session.lock:
        # Checked again here in case two uploads raced each other.
        if len(session.documents) >= settings.max_docs_per_session:
            raise PDFError(f"You can add up to {settings.max_docs_per_session} PDFs. Clear documents to add more.")
        session.store.add(chunks, vectors)
        session.documents.append(info)
    return info


def excerpt(text: str, limit: int = 240) -> str:
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit)
    return text[: cut if cut > limit // 2 else limit].rstrip(" ,;:") + "…"


def retrieve(session: Session, embedder: Embedder, settings: Settings, question: str) -> list[SearchHit]:
    """Top-k chunks for the question, keeping only those above the relevance floor."""
    query = embedder.embed_query(question)
    with session.lock:
        hits = session.store.search(query, settings.top_k)
    return [h for h in hits if h.score >= settings.min_relevance]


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
