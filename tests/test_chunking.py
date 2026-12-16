import re

import pytest

from app.chunker import chunk_pages, split_text
from app.pdf_loader import Page, PDFError, ScannedPDFError, clean_text, load_pdf

from .conftest import make_image_only_pdf, make_pdf

WORDS = " ".join(f"word{i}." if i % 12 == 11 else f"word{i}" for i in range(600))


def test_short_text_is_one_chunk():
    assert split_text("Just one short sentence.", 300, 50) == ["Just one short sentence."]


def test_empty_text_gives_no_chunks():
    assert split_text("   ", 300, 50) == []


def test_chunks_respect_size_and_cover_every_word():
    pieces = split_text(WORDS, 300, 50)
    assert len(pieces) > 5
    assert all(len(p) <= 300 for p in pieces)
    covered = set(re.findall(r"word\d+", " ".join(pieces)))
    assert covered == set(re.findall(r"word\d+", WORDS))


def test_neighbouring_chunks_overlap():
    pieces = split_text(WORDS, 300, 50)
    for left, right in zip(pieces, pieces[1:]):
        first_word_of_right = right.split()[0]
        assert first_word_of_right in left


def test_prefers_sentence_boundaries():
    pieces = split_text(WORDS, 300, 50)
    # Every piece but the last should end at a sentence break ("wordN.").
    assert all(p.endswith(".") for p in pieces[:-1])


def test_text_without_spaces_still_terminates():
    pieces = split_text("x" * 1000, 300, 50)
    assert "".join(pieces).count("x") >= 1000
    assert all(len(p) <= 300 for p in pieces)


def test_overlap_must_be_less_than_half():
    with pytest.raises(ValueError):
        split_text("abc", 300, 150)


def test_chunks_keep_file_name_and_page_number():
    pages = [Page(1, "Alpha " * 80), Page(2, ""), Page(3, "Gamma " * 10)]
    chunks = chunk_pages(pages, "doc1", "report.pdf", 300, 50)
    assert {c.page for c in chunks} == {1, 3}  # empty page 2 makes no chunks
    assert all(c.doc_name == "report.pdf" and c.doc_id == "doc1" for c in chunks)
    assert all("Alpha" in c.text for c in chunks if c.page == 1)
    assert all("Gamma" in c.text for c in chunks if c.page == 3)


def test_clean_text_joins_hyphenated_words_and_spaces():
    assert clean_text("retrie-\nval  augmented\n\ngeneration") == "retrieval augmented generation"


def test_pdf_pages_map_to_the_right_numbers():
    data = make_pdf(["Intro about apples.", "Chapter on bananas.", "Notes on cherries."])
    pages = load_pdf(data, max_pages=10)
    assert [p.number for p in pages] == [1, 2, 3]
    assert "bananas" in pages[1].text
    assert "cherries" in pages[2].text


def test_scanned_pdf_gets_a_clear_message():
    with pytest.raises(ScannedPDFError, match="Scanned"):
        load_pdf(make_image_only_pdf(), max_pages=10)


def test_page_limit():
    with pytest.raises(PDFError, match="3 pages. The limit is 2"):
        load_pdf(make_pdf(["a", "b", "c"]), max_pages=2)


def test_non_pdf_bytes():
    with pytest.raises(PDFError, match="isn't a PDF"):
        load_pdf(b"hello, I am a text file", max_pages=10)


def test_damaged_pdf():
    with pytest.raises(PDFError):
        load_pdf(b"%PDF-1.7\n this is not really a pdf", max_pages=10)
