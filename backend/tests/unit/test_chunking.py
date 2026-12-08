import itertools

from app.rag.chunking import assemble_document, chunk_document
from app.rag.cleaning import clean_text, is_heading
from app.rag.parsing import PageText
from app.rag.text import estimate_tokens, split_sentences

LOREM = (
    "Solid-state batteries replace the liquid electrolyte with a solid one. "
    "This change improves thermal stability and energy density. "
    "However, manufacturing costs remain significantly higher than for lithium-ion cells. "
)


def _pages(n: int, paragraphs: int = 6) -> list[PageText]:
    return [PageText(i, "\n\n".join(f"Page {i} paragraph {p}. " + LOREM for p in range(paragraphs)))
            for i in range(1, n + 1)]


def test_chunk_text_is_exact_slice_of_document() -> None:
    doc, chunks = chunk_document(_pages(3), chunk_size=120, chunk_overlap=20)
    assert chunks, "expected chunks"
    for c in chunks:
        assert doc.text[c.char_start:c.char_end] == c.text
        assert c.token_count <= 120 * 1.2  # packing respects the budget (estimate tolerance)


def test_page_numbers_follow_offsets() -> None:
    doc, chunks = chunk_document(_pages(3), chunk_size=80, chunk_overlap=0)
    pages_seen = {c.page_start for c in chunks} | {c.page_end for c in chunks}
    assert pages_seen == {1, 2, 3}
    for c in chunks:
        assert c.page_start <= c.page_end
        assert f"Page {c.page_start}" in c.text or c.page_start == doc.page_at(c.char_start)


def test_chunks_do_not_span_pages_when_pages_are_substantial() -> None:
    _, chunks = chunk_document(_pages(3, paragraphs=4), chunk_size=400, chunk_overlap=40)
    assert all(c.page_start == c.page_end for c in chunks)
    assert [c.page_start for c in chunks] == [1, 2, 3]


def test_overlap_repeats_trailing_sentences() -> None:
    _, chunks = chunk_document(_pages(1, paragraphs=10), chunk_size=100, chunk_overlap=40)
    overlapping = sum(1 for a, b in itertools.pairwise(chunks) if b.char_start < a.char_end)
    assert overlapping >= 1


def test_zero_overlap_produces_disjoint_chunks() -> None:
    _, chunks = chunk_document(_pages(2), chunk_size=100, chunk_overlap=0)
    for a, b in itertools.pairwise(chunks):
        assert b.char_start >= a.char_end


def test_long_sentence_is_split_into_windows() -> None:
    long_sentence = " ".join(["word"] * 900) + "."
    _, chunks = chunk_document([PageText(1, long_sentence)], chunk_size=100, chunk_overlap=10)
    assert len(chunks) >= 8
    assert all(c.token_count <= 130 for c in chunks)


def test_sections_are_tracked_from_headings() -> None:
    text = "1. Introduction\n" + LOREM * 3 + "\n\n2. Results\n" + LOREM * 3
    _, chunks = chunk_document([PageText(1, text)], chunk_size=60, chunk_overlap=0)
    sections = {c.section for c in chunks}
    assert "1. Introduction" in sections and "2. Results" in sections


def test_empty_pages_are_skipped() -> None:
    doc = assemble_document([PageText(1, ""), PageText(2, "Hello world."), PageText(3, "   ")])
    assert doc.text == "Hello world."
    assert doc.page_at(0) == 2


def test_invalid_parameters_rejected() -> None:
    import pytest

    with pytest.raises(ValueError):
        chunk_document([PageText(1, "x")], chunk_size=50, chunk_overlap=50)


def test_clean_text_repairs_hyphenation_and_whitespace() -> None:
    raw = "The infor-\nmation   system​ works.\r\n\r\n\r\n\r\nNext   para."
    assert clean_text(raw) == "The information system works.\n\nNext para."


def test_heading_detection() -> None:
    assert is_heading("2.1 Experimental Setup")
    assert is_heading("EXECUTIVE SUMMARY")
    assert is_heading("# Market Analysis")
    assert not is_heading("This is a normal sentence that ends with a period.")
    assert is_heading("Vendor Memo — Q3 Battery Maintenance (fictional test document)")
    assert not is_heading("the memo was reviewed (see appendix)")
    assert is_heading("2. Eligibility")
    assert not is_heading("3. Include auxiliary loads when reporting efficiency.")


def test_sentence_split_handles_abbreviations() -> None:
    text = "Dr. Smith measured 3.5 kWh. The result, e.g. the peak, was stable. Done!"
    spans = split_sentences(text)
    assert len(spans) == 3


def test_token_estimate_monotonic() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("one two three") < estimate_tokens("one two three four five six")
