"""Upload progress stream and the bundled sample PDF."""

import json

import pytest
from fastapi.testclient import TestClient

import app.routes as routes
from app.main import create_app
from app.pdf_loader import PDFError
from app.rag import EMBED_BATCH, add_document_steps, parse_pdf
from app.sessions import DocumentInfo, SessionManager

from .conftest import FakeChat, FakeEmbedder, make_pdf, make_settings


def events(res):
    return [json.loads(line) for line in res.text.splitlines() if line.strip()]


def client(**settings) -> TestClient:
    return TestClient(create_app(make_settings(**settings), embedder=FakeEmbedder(), chat=FakeChat()))


def long_pdf(pages: int = 6) -> bytes:
    return make_pdf([f"Page {i}. " + "Lorem ipsum dolor sit amet, consectetur. " * 40 for i in range(pages)])


def test_upload_streams_stage_progress_and_done():
    with client(chunk_size=300, chunk_overlap=50) as c:
        res = c.post("/api/documents", files={"file": ("long.pdf", long_pdf(), "application/pdf")})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/x-ndjson")
    evs = events(res)

    first, *progress, last = evs
    assert first["type"] == "stage" and first["stage"] == "indexing"
    assert first["pages"] == 6 and first["done"] == 0
    total = first["total"]
    assert total > EMBED_BATCH  # several batches, so several progress events

    assert all(e["type"] == "progress" and e["total"] == total for e in progress)
    done_counts = [e["done"] for e in progress]
    assert done_counts == sorted(done_counts)
    assert done_counts[-1] == total
    assert len(progress) == -(-total // EMBED_BATCH)

    assert last["type"] == "done"
    assert last["document"]["name"] == "long.pdf"
    assert last["document"]["chunks"] == total
    assert [d["name"] for d in last["documents"]] == ["long.pdf"]


def test_reading_errors_are_plain_http_errors_before_the_stream():
    with client() as c:
        res = c.post("/api/documents", files={"file": ("x.pdf", b"%PDF-1.4 broken", "application/pdf")})
    assert res.status_code == 422
    assert "couldn't be read" in res.json()["detail"]


def test_indexing_failure_is_reported_in_the_stream(monkeypatch):
    def failing_steps(*args, **kwargs):
        yield {"type": "progress", "done": 1, "total": 2}
        raise PDFError("You can add up to 3 PDFs. Clear documents to add more.")

    monkeypatch.setattr(routes, "add_document_steps", failing_steps)
    with client() as c:
        res = c.post("/api/documents", files={"file": ("a.pdf", make_pdf(["hello"]), "application/pdf")})
        evs = events(res)
        assert evs[-1] == {
            "type": "error",
            "stage": "indexing",
            "message": "You can add up to 3 PDFs. Clear documents to add more.",
        }
        assert c.get("/api/session").json()["documents"] == []


def test_add_document_steps_rechecks_the_document_limit():
    settings = make_settings(max_docs_per_session=1)
    session = SessionManager(dim=FakeEmbedder.dim, ttl_seconds=60, max_sessions=5).get_or_create("s")
    session.documents.append(DocumentInfo(id="x", name="other.pdf", pages=1, chunks=1))
    parsed = parse_pdf(settings, "a.pdf", make_pdf(["hello world"]))
    with pytest.raises(PDFError, match="up to 1 PDFs"):
        list(add_document_steps(session, FakeEmbedder(), settings, parsed))
    assert len(session.store) == 0


def test_sample_pdf_is_indexed_without_a_file():
    with client() as c:
        res = c.post("/api/documents/sample")
        assert res.status_code == 200
        done = events(res)[-1]
        assert done["type"] == "done"
        assert done["document"]["name"] == "sample-handbook.pdf"
        assert done["document"]["pages"] == 5

        # It's a normal document now: it can be asked about and cited.
        ask = c.post("/api/ask", json={"question": "When is dinner served?"})
        sources = next(e for e in events(ask) if e["type"] == "sources")["sources"]
        assert sources[0]["doc"] == "sample-handbook.pdf"


def test_sample_pdf_only_once_per_session():
    with client() as c:
        assert c.post("/api/documents/sample").status_code == 200
        res = c.post("/api/documents/sample")
    assert res.status_code == 409
    assert "already added" in res.json()["detail"]


def test_sample_pdf_counts_toward_the_document_limit():
    with client(max_docs_per_session=1) as c:
        c.post("/api/documents", files={"file": ("a.pdf", make_pdf(["hello"]), "application/pdf")})
        res = c.post("/api/documents/sample")
    assert res.status_code == 400


def test_sample_pdf_is_rate_limited_like_uploads():
    with client(rate_limit_per_minute=2) as c:
        ip = {"X-Forwarded-For": "203.0.113.9"}
        assert c.post("/api/documents/sample", headers=ip).status_code == 200
        assert c.delete("/api/documents").status_code == 200
        assert c.post("/api/documents/sample", headers=ip).status_code == 200
        res = c.post("/api/documents/sample", headers=ip)
    assert res.status_code == 429
    assert "Retry-After" in res.headers
