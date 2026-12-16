"""Measure peak memory while loading the model and indexing a large PDF.

    python scripts/memory_check.py

Builds a dense 100-page PDF (the default page limit), indexes it the same way
the server does, and prints resident memory (RSS) at each stage plus the peak.
Render's free tier gives 512 MB, so the peak should stay well below that.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import psutil
from fpdf import FPDF

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import load_settings  # noqa: E402
from app.rag import index_pdf  # noqa: E402
from app.sessions import SessionManager  # noqa: E402

PROC = psutil.Process()
LIMIT_MB = 512


def mb(n: int) -> float:
    return n / 1024 / 1024


class PeakSampler(threading.Thread):
    """Polls RSS every 20 ms and keeps the highest value seen."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.peak = PROC.memory_info().rss
        self._done = threading.Event()

    def run(self) -> None:
        while not self._done.is_set():
            self.peak = max(self.peak, PROC.memory_info().rss)
            time.sleep(0.02)

    def stop(self) -> float:
        self._done.set()
        self.join()
        return mb(self.peak)


def build_pdf(pages: int) -> bytes:
    paragraph = (
        "Retrieval augmented generation combines a search step with a language model. "
        "Each page of this test document is filled with ordinary sentences so that the "
        "text extractor, the chunker and the embedding model all do realistic work. "
    )
    pdf = FPDF()
    pdf.set_font("Helvetica", size=10)
    for i in range(pages):
        pdf.add_page()
        pdf.multi_cell(0, 5, f"Page {i + 1}. " + paragraph * 14)
    return bytes(pdf.output())


def main() -> None:
    settings = load_settings()
    sampler = PeakSampler()
    sampler.start()
    stages: list[tuple[str, float]] = [("Python + app imports", mb(PROC.memory_info().rss))]

    from app.embeddings import FastEmbedder

    embedder = FastEmbedder(settings.embedding_model, settings.embedding_cache_dir)
    stages.append(("Embedding model loaded", mb(PROC.memory_info().rss)))

    data = build_pdf(settings.max_pages)
    session = SessionManager(embedder.dim, 600, 10).get_or_create("memory-check")
    start = time.perf_counter()
    info = index_pdf(session, embedder, settings, "big.pdf", data)
    took = time.perf_counter() - start
    stages.append((f"Indexed {info.pages} pages / {info.chunks} chunks", mb(PROC.memory_info().rss)))

    peak = sampler.stop()

    print(f"{'stage':40} {'RSS MB':>8}")
    for name, value in stages:
        print(f"{name:40} {value:8.0f}")
    print(f"{'PEAK during the run':40} {peak:8.0f}")
    print(f"\nPDF size {mb(len(data)):.1f} MB, indexing took {took:.1f} s.")
    verdict = "OK" if peak < LIMIT_MB * 0.7 else "TOO CLOSE"
    print(f"Peak is {peak / LIMIT_MB:.0%} of Render's {LIMIT_MB} MB: {verdict}")


if __name__ == "__main__":
    main()
