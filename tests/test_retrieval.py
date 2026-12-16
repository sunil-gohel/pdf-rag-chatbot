"""Retrieval with the real embedding model (downloaded once into .model_cache)."""

import pytest

from app.config import load_settings
from app.embeddings import FastEmbedder
from app.rag import index_pdf, retrieve
from app.sessions import SessionManager

from .conftest import SAMPLE_PDF, make_settings


@pytest.fixture(scope="module")
def embedder():
    settings = load_settings()
    return FastEmbedder(settings.embedding_model, settings.embedding_cache_dir)


@pytest.fixture(scope="module")
def session(embedder):
    manager = SessionManager(dim=embedder.dim, ttl_seconds=600, max_sessions=5)
    session = manager.get_or_create("retrieval-test")
    index_pdf(session, embedder, make_settings(chunk_size=900, chunk_overlap=150), "sample.pdf", SAMPLE_PDF.read_bytes())
    return session


@pytest.mark.parametrize(
    "question, page",
    [
        ("Who founded the field station?", 1),
        ("What should I do if I see a bear?", 2),
        ("On which days can drones be flown?", 3),
        ("What time is dinner?", 4),
        ("How long does data stay private?", 5),
    ],
)
def test_top_hit_is_the_right_page(embedder, session, question, page):
    hits = retrieve(session, embedder, make_settings(top_k=3, min_relevance=0.0), question)
    assert hits[0].chunk.page == page
    assert hits[0].chunk.doc_name == "sample.pdf"


def test_scores_are_cosine_similarities(embedder, session):
    hits = retrieve(session, embedder, make_settings(top_k=5, min_relevance=0.0), "dinner time")
    scores = [h.score for h in hits]
    assert scores == sorted(scores, reverse=True)
    assert all(-1.0 <= s <= 1.0 for s in scores)


def test_relevance_floor_drops_unrelated_questions(embedder, session):
    floor = load_settings().min_relevance
    hits = retrieve(session, embedder, make_settings(min_relevance=floor), "What is the capital of France?")
    assert hits == []
