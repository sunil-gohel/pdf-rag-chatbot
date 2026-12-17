"""Server side of the PDF preview: sample PDF file, sample flag, gzip and pdf.js files."""

import gzip
import json

from fastapi.testclient import TestClient

from app.main import STATIC_DIR, create_app
from app.routes import SAMPLE_PDF

from .conftest import FakeChat, FakeEmbedder, make_pdf, make_settings


def client(chat=None) -> TestClient:
    return TestClient(create_app(make_settings(), embedder=FakeEmbedder(), chat=chat or FakeChat()))


def events(res):
    return [json.loads(line) for line in res.text.splitlines() if line.strip()]


def test_sample_pdf_file_is_served_for_previews():
    with client() as c:
        res = c.get("/api/sample.pdf")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"].startswith("inline")
    assert res.content == SAMPLE_PDF.read_bytes()
    assert res.content.startswith(b"%PDF")


def test_sample_document_is_flagged_so_the_browser_can_fetch_it_again():
    with client() as c:
        done = events(c.post("/api/documents/sample"))[-1]
        assert done["document"]["is_sample"] is True
        upload = c.post("/api/documents", files={"file": ("mine.pdf", make_pdf(["hello there"]), "application/pdf")})
        mine = events(upload)[-1]["document"]
        assert mine["is_sample"] is False
        listed = {d["name"]: d["is_sample"] for d in c.get("/api/session").json()["documents"]}
    assert listed == {"sample-handbook.pdf": True, "mine.pdf": False}


def test_uploaded_file_named_like_the_sample_is_not_the_sample():
    with client() as c:
        upload = c.post(
            "/api/documents", files={"file": ("sample-handbook.pdf", make_pdf(["my own text"]), "application/pdf")}
        )
        assert events(upload)[-1]["document"]["is_sample"] is False


def test_static_files_are_gzipped():
    with client() as c:
        for path in ["/static/app.js", "/static/styles.css", "/static/vendor/pdfjs/pdf.min.mjs"]:
            res = c.get(path, headers={"Accept-Encoding": "gzip"})
            assert res.status_code == 200, path
            assert res.headers.get("content-encoding") == "gzip", path
            assert "accept-encoding" in res.headers.get("vary", "").lower(), path


def test_gzipped_pdfjs_is_much_smaller():
    raw = (STATIC_DIR / "vendor/pdfjs/pdf.worker.min.mjs").read_bytes()
    assert len(gzip.compress(raw)) < len(raw) / 2


def test_answer_stream_is_never_gzipped():
    # Compressing NDJSON can hold tokens back, so the answer would stop streaming word by word.
    with client(FakeChat(["Dinner is at 7 pm ", "[1]."])) as c:
        c.post("/api/documents", files={"file": ("h.pdf", make_pdf(["Dinner is at 7 pm."]), "application/pdf")})
        res = c.post("/api/ask", json={"question": "dinner?"}, headers={"Accept-Encoding": "gzip"})
        upload = c.post(
            "/api/documents",
            files={"file": ("g.pdf", make_pdf(["Lunch is at noon."]), "application/pdf")},
            headers={"Accept-Encoding": "gzip"},
        )
        session = c.get("/api/session", headers={"Accept-Encoding": "gzip"})
    assert res.status_code == 200
    assert "content-encoding" not in res.headers
    assert "content-encoding" not in upload.headers
    assert "content-encoding" not in session.headers


def test_pdfjs_modules_are_served_as_javascript():
    with client() as c:
        for name in ["pdf.min.mjs", "pdf.worker.min.mjs"]:
            res = c.get(f"/static/vendor/pdfjs/{name}")
            assert res.status_code == 200
            assert res.headers["content-type"].startswith("text/javascript"), name


def test_pdfjs_license_ships_with_it():
    assert "Apache License" in (STATIC_DIR / "vendor/pdfjs/LICENSE").read_text()
