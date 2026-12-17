"""API tests with a fake embedder and a mocked Groq client (no network)."""

import json
from types import SimpleNamespace

import groq
import httpx
import pytest
from fastapi.testclient import TestClient

from app.llm import NOT_FOUND, GroqChat, LLMError
from app.main import SESSION_COOKIE, create_app
from app.rag import NO_ANSWER_MESSAGE, NOT_CONFIGURED_MESSAGE

from .conftest import FakeChat, FakeEmbedder, make_image_only_pdf, make_pdf, make_settings

HANDBOOK = make_pdf(
    [
        "The station was founded in 2009 by Dr. Mira Okafor.",
        "Dinner is served at 7 pm in the main hall. Breakfast starts at 6:30 am.",
    ]
)


def make_client(chat=None, **settings) -> TestClient:
    app = create_app(make_settings(**settings), embedder=FakeEmbedder(), chat=chat)
    return TestClient(app)


def upload(client, data=HANDBOOK, name="handbook.pdf"):
    return client.post("/api/documents", files={"file": (name, data, "application/pdf")})


def stream_events(res):
    return [json.loads(line) for line in res.text.splitlines() if line.strip()]


def ask(client, question):
    res = client.post("/api/ask", json={"question": question})
    events = [json.loads(line) for line in res.text.splitlines() if line.strip()]
    return res, events


def test_health():
    with make_client() as client:
        body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["embedding_model_loaded"] is True


def test_index_page_is_served():
    with make_client() as client:
        res = client.get("/")
    assert res.status_code == 200
    assert "PDF Chat" in res.text


def test_upload_then_ask_streams_answer_with_citation():
    chat = FakeChat(["Dinner is at ", "7 pm [1]."])
    with make_client(chat=chat) as client:
        res = upload(client)
        assert res.status_code == 200
        done = stream_events(res)[-1]
        assert done["type"] == "done"
        assert done["document"]["pages"] == 2
        assert SESSION_COOKIE in client.cookies

        res, events = ask(client, "When is dinner served?")

    assert res.headers["content-type"].startswith("application/x-ndjson")
    types = [e["type"] for e in events]
    # Sources come first, so the UI can label [1] as "p.2" while the answer streams.
    assert types == ["sources", "token", "token", "done"]
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Dinner is at 7 pm [1]."

    sources = events[0]["sources"]
    assert [s["n"] for s in sources] == list(range(1, len(sources) + 1))  # every excerpt the model saw
    assert sources[0]["doc"] == "handbook.pdf"
    assert sources[0]["page"] == 2
    # File, page and the chunk text (only used to highlight the passage in the PDF preview).
    assert all(set(s) == {"n", "doc", "page", "score", "text"} for s in sources)
    assert "Dinner is served at 7 pm" in sources[0]["text"]

    # The model only ever sees retrieved excerpts, labelled with file and page.
    system, user = chat.calls[0]
    assert "ONLY the numbered excerpts" in system
    assert "[1] handbook.pdf, page 2:" in user


def test_model_refusal_becomes_a_friendly_no_answer():
    chat = FakeChat(["NOT_IN", "_DOCU", "MENTS"])
    with make_client(chat=chat) as client:
        upload(client)
        _, events = ask(client, "When is dinner?")
    assert events == [{"type": "no_answer", "message": NO_ANSWER_MESSAGE}]


def test_nothing_relevant_skips_the_llm():
    chat = FakeChat()
    with make_client(chat=chat, min_relevance=0.99) as client:
        upload(client)
        _, events = ask(client, "quantum chromodynamics lattice")
    assert events[0]["type"] == "no_answer"
    assert chat.calls == []


def test_llm_error_mid_stream_is_reported():
    chat = FakeChat(["Partial answer"], error=LLMError("The AI service is busy right now."))
    with make_client(chat=chat) as client:
        upload(client)
        _, events = ask(client, "dinner")
    assert [e["type"] for e in events] == ["sources", "token", "error"]
    assert events[1] == {"type": "token", "text": "Partial answer"}
    assert events[-1] == {"type": "error", "message": "The AI service is busy right now."}


def test_missing_api_key_gives_clear_message():
    with make_client(chat=None) as client:
        assert client.get("/api/session").json()["llm_configured"] is False
        upload(client)
        _, events = ask(client, "dinner")
    assert events == [{"type": "error", "message": NOT_CONFIGURED_MESSAGE}]


def test_sessions_are_isolated_between_browsers():
    with make_client(chat=FakeChat()) as alice:
        bob = TestClient(alice.app)  # same server, separate cookie jar
        upload(alice)
        assert len(alice.get("/api/session").json()["documents"]) == 1
        assert bob.get("/api/session").json()["documents"] == []

        res, _ = ask(bob, "When is dinner?")
        assert res.status_code == 400

        # Bob clearing his session must not touch Alice's documents.
        bob.delete("/api/documents")
        assert len(alice.get("/api/session").json()["documents"]) == 1

        alice.delete("/api/documents")
        assert alice.get("/api/session").json()["documents"] == []


def test_forged_session_cookie_is_replaced():
    with make_client() as client:
        client.cookies.set(SESSION_COOKIE, "not-a-uuid")
        res = client.get("/api/session")
    assert SESSION_COOKIE in res.cookies
    assert res.cookies[SESSION_COOKIE] != "not-a-uuid"


@pytest.mark.parametrize(
    "name, data, status, message",
    [
        ("notes.txt", b"hello", 400, "Only PDF files"),
        ("empty.pdf", b"", 400, "empty"),
        ("fake.pdf", b"not a pdf at all", 422, "isn't a PDF"),
        ("scan.pdf", make_image_only_pdf(), 422, "No text found"),
        ("long.pdf", make_pdf([f"page {i}" for i in range(12)]), 422, "The limit is 10 pages"),
    ],
)
def test_upload_errors_have_clear_messages(name, data, status, message):
    with make_client() as client:
        res = upload(client, data=data, name=name)
    assert res.status_code == status
    assert message in res.json()["detail"]


def test_upload_size_limit():
    big = b"%PDF-1.4\n" + b"0" * (2 * 1024 * 1024 + 10)
    with make_client(max_upload_mb=2) as client:
        res = upload(client, data=big, name="big.pdf")
    assert res.status_code == 413
    assert "larger than 2 MB" in res.json()["detail"]


def test_duplicate_and_too_many_documents():
    with make_client(max_docs_per_session=2) as client:
        assert upload(client, name="a.pdf").status_code == 200
        assert upload(client, name="a.pdf").status_code == 409
        assert upload(client, name="b.pdf").status_code == 200
        res = upload(client, name="c.pdf")
    assert res.status_code == 400
    assert "up to 2 PDFs" in res.json()["detail"]


def test_question_validation():
    with make_client(chat=FakeChat()) as client:
        upload(client)
        assert client.post("/api/ask", json={"question": "   "}).status_code == 400
        assert client.post("/api/ask", json={"question": "x" * 1001}).status_code == 400


def test_rate_limit_uses_forwarded_ip():
    with make_client(chat=FakeChat(), rate_limit_per_minute=2) as client:
        upload(client, name="a.pdf")
        first_ip = {"X-Forwarded-For": "203.0.113.5, 10.0.0.1"}
        for _ in range(2):
            assert client.post("/api/ask", json={"question": "dinner"}, headers=first_ip).status_code == 200
        res = client.post("/api/ask", json={"question": "dinner"}, headers=first_ip)
        assert res.status_code == 429
        assert "Retry-After" in res.headers
        other_ip = {"X-Forwarded-For": "198.51.100.7"}
        assert client.post("/api/ask", json={"question": "dinner"}, headers=other_ip).status_code == 200


# ---------- GroqChat with a mocked client ----------


def _chunk(text):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])


def test_groq_chat_streams_and_hides_reasoning():
    chat = GroqChat("test-key", "openai/gpt-oss-120b", "low", 10)
    seen = {}

    def fake_create(**kwargs):
        seen.update(kwargs)
        return iter([_chunk("Hel"), SimpleNamespace(choices=[]), _chunk(None), _chunk("lo")])

    chat._client.chat.completions.create = fake_create
    assert "".join(chat.stream("sys", "user")) == "Hello"
    assert seen["stream"] is True
    assert seen["include_reasoning"] is False
    assert seen["reasoning_effort"] == "low"
    assert seen["model"] == "openai/gpt-oss-120b"
    assert "reasoning_format" not in seen


_REQUEST = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


@pytest.mark.parametrize(
    "error, message",
    [
        (groq.RateLimitError("slow down", response=httpx.Response(429, request=_REQUEST), body=None), "busy"),
        (groq.AuthenticationError("bad key", response=httpx.Response(401, request=_REQUEST), body=None), "key"),
        (groq.APITimeoutError(request=_REQUEST), "too long"),
        (groq.APIConnectionError(request=_REQUEST), "Couldn't reach"),
        (groq.InternalServerError("boom", response=httpx.Response(500, request=_REQUEST), body=None), "had a problem"),
    ],
)
def test_groq_errors_become_friendly_messages(error, message):
    chat = GroqChat("test-key", "openai/gpt-oss-120b", "low", 10)

    def fake_create(**kwargs):
        raise error

    chat._client.chat.completions.create = fake_create
    with pytest.raises(LLMError, match=message):
        list(chat.stream("sys", "user"))


def test_not_found_marker_constant_matches_prompt():
    from app.llm import SYSTEM_PROMPT

    assert NOT_FOUND in SYSTEM_PROMPT
