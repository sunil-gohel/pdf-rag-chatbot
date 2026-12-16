"""Turn PDF bytes into page-numbered text with pypdf (BSD licensed)."""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass

from pypdf import PdfReader

log = logging.getLogger(__name__)


class PDFError(Exception):
    """A problem with an uploaded PDF. The message is safe to show to the user."""


class ScannedPDFError(PDFError):
    pass


@dataclass(frozen=True)
class Page:
    number: int  # 1-based, as a reader would count it
    text: str


_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")
_WHITESPACE = re.compile(r"\s+")


def clean_text(text: str) -> str:
    """Join words split across lines and collapse all whitespace to single spaces."""
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    return _WHITESPACE.sub(" ", text).strip()


def load_pdf(data: bytes, max_pages: int) -> list[Page]:
    if not data.startswith(b"%PDF"):
        raise PDFError("This file isn't a PDF.")

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise PDFError("Password-protected PDFs aren't supported.")
        page_count = len(reader.pages)
    except PDFError:
        raise
    except Exception as exc:  # pypdf raises many different error types
        log.info("Unreadable PDF: %s", exc)
        raise PDFError("This PDF couldn't be read. It may be damaged.") from exc

    if page_count == 0:
        raise PDFError("This PDF has no pages.")
    if page_count > max_pages:
        raise PDFError(
            f"This PDF has {page_count} pages. The limit is {max_pages} pages."
        )

    pages: list[Page] = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            raw = page.extract_text() or ""
        except Exception as exc:
            log.info("Could not extract text from page %d: %s", number, exc)
            raw = ""
        pages.append(Page(number=number, text=clean_text(raw)))

    if not any(page.text for page in pages):
        raise ScannedPDFError(
            "No text found in this PDF. Scanned (image-only) PDFs aren't supported yet."
        )
    return pages
