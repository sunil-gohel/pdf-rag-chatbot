"""Split page text into overlapping chunks that remember their file and page.

Chunks never cross a page boundary, so every citation points at one exact page.
"""

from __future__ import annotations

from dataclasses import dataclass

from .pdf_loader import Page

# Preferred places to end a chunk, best first.
_BREAKS = (". ", "? ", "! ", "; ", ", ", " ")


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    doc_name: str
    page: int
    text: str


def split_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Split text into pieces of at most chunk_size characters.

    Each piece tries to end at a sentence (or at least a word) boundary in its
    second half, and the next piece starts about `overlap` characters earlier,
    on a word boundary, so a sentence cut at the edge still appears whole once.
    """
    if overlap >= chunk_size // 2:
        raise ValueError("overlap must be smaller than half of chunk_size")

    text = text.strip()
    pieces: list[str] = []
    start = 0
    length = len(text)

    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            window_start = start + chunk_size // 2
            for sep in _BREAKS:
                idx = text.rfind(sep, window_start, end)
                if idx != -1:
                    end = idx + len(sep)
                    break

        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= length:
            break

        next_start = end - overlap
        if overlap:
            space = text.find(" ", next_start, end)
            if space != -1:
                next_start = space + 1
        # Always move forward, even on text with no spaces.
        start = max(next_start, start + 1)

    return pieces


def chunk_pages(
    pages: list[Page], doc_id: str, doc_name: str, chunk_size: int, overlap: int
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for page in pages:
        for piece in split_text(page.text, chunk_size, overlap):
            chunks.append(Chunk(doc_id=doc_id, doc_name=doc_name, page=page.number, text=piece))
    return chunks
