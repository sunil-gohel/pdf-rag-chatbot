"""gpt-oss sometimes cites as 【1】 instead of [1]; the stream must normalize it."""

import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.rag import _CITATION, normalize_citations

from .conftest import FakeChat, FakeEmbedder, make_pdf, make_settings


def run(tokens):
    return "".join(normalize_citations(iter(tokens)))


@pytest.mark.parametrize(
    "tokens, expected",
    [
        (["Dinner is at 7 pm 【1】."], "Dinner is at 7 pm [1]."),
        (["Dinner ", "【", "1", "】", "."], "Dinner [1]."),  # bracket split across tokens
        (["A 【1", "】【2】 B"], "A [1][2] B"),
        (["See 【3†L4", "-L9】 here"], "See [3] here"),  # gpt-oss style suffix
        (["Already fine [2]."], "Already fine [2]."),
        (["Ends with 【"], "Ends with 【"),  # unfinished bracket is flushed, not lost
        (["【not a citation at all, just text】"], "【not a citation at all, just text】"),
    ],
)
def test_stream_normalizes_fullwidth_citations(tokens, expected):
    assert run(tokens) == expected


def test_partial_citation_is_held_until_complete():
    out = list(normalize_citations(iter(["Dinner 【", "1", "】 ok"])))
    assert out == ["Dinner ", "[1] ok"]
    assert all("【" not in piece for piece in out)


def test_long_unclosed_bracket_is_not_held_forever():
    out = list(normalize_citations(iter(["【" + "x" * 40, " more"])))
    assert out[0].startswith("【xxx")  # released at once, not buffered


def test_citation_regex_reads_both_styles():
    text = "a [1] b 【2】 c 【3†L1-L2】 d [12]"
    assert _CITATION.findall(text) == ["1", "2", "3", "12"]


def test_api_streams_square_citations_and_maps_sources():
    pdf = make_pdf(["Founded in 2009.", "Dinner is served at 7 pm in the main hall."])
    chat = FakeChat(["Dinner is at 7 pm ", "【", "1", "】", "."])
    app = create_app(make_settings(), embedder=FakeEmbedder(), chat=chat)
    with TestClient(app) as client:
        client.post("/api/documents", files={"file": ("h.pdf", pdf, "application/pdf")})
        res = client.post("/api/ask", json={"question": "When is dinner served?"})

    events = [json.loads(line) for line in res.text.splitlines() if line.strip()]
    text = "".join(e["text"] for e in events if e["type"] == "token")
    assert text == "Dinner is at 7 pm [1]."
    sources = next(e for e in events if e["type"] == "sources")["sources"]
    assert [s["n"] for s in sources] == [1]
    assert sources[0]["page"] == 2
