"""Retrieval eval: does the right page come back, and where should MIN_RELEVANCE sit?

    python eval/run_eval.py

Indexes eval/sample.pdf with the real embedding model, asks every question in
eval/questions.json, and prints:
  1. hit@1 / hit@k for questions whose answer is in the PDF,
  2. a sweep of relevance thresholds: how many answerable questions keep their
     right page and how many off-topic questions are refused before the LLM.

"near_topic" questions mention things in the PDF but ask for a fact it doesn't
have. Retrieval can't tell those apart; the LLM's "not in documents" rule
handles them, so they're reported but not used to pick the threshold.
No Groq key is needed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import load_settings  # noqa: E402
from app.embeddings import FastEmbedder  # noqa: E402
from app.rag import index_pdf  # noqa: E402
from app.sessions import SessionManager  # noqa: E402

HERE = Path(__file__).parent


def main() -> None:
    settings = load_settings()
    questions = json.loads((HERE / "questions.json").read_text())
    embedder = FastEmbedder(settings.embedding_model, settings.embedding_cache_dir)
    session = SessionManager(embedder.dim, 600, 1).get_or_create("eval")
    info = index_pdf(session, embedder, settings, "sample.pdf", (HERE / "sample.pdf").read_bytes())
    print(f"Indexed sample.pdf: {info.pages} pages, {info.chunks} chunks, model {settings.embedding_model}\n")

    rows = []
    for q in questions:
        hits = session.store.search(embedder.embed_query(q["question"]), settings.top_k)
        rows.append({**q, "hits": [(h.chunk.page, h.score) for h in hits]})

    answerable = [r for r in rows if r["page"] is not None]
    off_topic = [r for r in rows if r.get("kind") == "off_topic"]
    near_topic = [r for r in rows if r.get("kind") == "near_topic"]

    print(f"{'question':58} {'want':>4} {'got':>4} {'score':>6}")
    for r in rows:
        page, score = r["hits"][0]
        want = r["page"] if r["page"] is not None else "-"
        mark = "" if r["page"] is None else ("  ok" if page == r["page"] else "  MISS")
        print(f"{r['question'][:58]:58} {want!s:>4} {page:>4} {score:6.3f}{mark}")

    hit1 = sum(r["hits"][0][0] == r["page"] for r in answerable)
    hitk = sum(any(p == r["page"] for p, _ in r["hits"]) for r in answerable)
    print(f"\nhit@1: {hit1}/{len(answerable)}   hit@{settings.top_k}: {hitk}/{len(answerable)}")

    # Threshold sweep. An answerable question "passes" if its right page is
    # still among the kept hits; an off-topic one passes if nothing is kept.
    print(f"\n{'threshold':>9}  {'answerable kept':>15}  {'off-topic refused':>17}  {'near-topic refused':>18}")
    best: list[float] = []
    best_score = -1
    for step in range(30, 71, 2):
        t = step / 100
        kept = sum(any(p == r["page"] and s >= t for p, s in r["hits"]) for r in answerable)
        refused = sum(r["hits"][0][1] < t for r in off_topic)
        near = sum(r["hits"][0][1] < t for r in near_topic)
        score = kept + refused
        print(f"{t:9.2f}  {kept:>8}/{len(answerable):<6}  {refused:>9}/{len(off_topic):<7}  {near:>10}/{len(near_topic):<7}")
        if kept == len(answerable) and score > best_score:
            best_score, best = score, [t]
        elif kept == len(answerable) and score == best_score:
            best.append(t)

    if best:
        pick = round(best[len(best) // 2], 2)  # middle of the best range = most margin
        print(f"\nBest range {best[0]:.2f}–{best[-1]:.2f}. Suggested MIN_RELEVANCE={pick:.2f} "
              f"(current {settings.min_relevance:.2f}).")
    else:
        print("\nNo threshold keeps every answerable question; check chunking or the model.")


if __name__ == "__main__":
    main()
