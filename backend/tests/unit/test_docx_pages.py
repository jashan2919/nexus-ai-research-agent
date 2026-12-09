"""DOCX page numbers: blank pages count, and Word's rendered-break marker does not double-count a hard break."""

from __future__ import annotations

import io

import docx
from docx.oxml import OxmlElement

from app.rag.parsing import extract_bytes

BREAK = "<break>"
RENDERED = "<rendered>"  # where Word last rendered a page break: the paragraph starts a new page


def _docx(blocks: list[str]) -> bytes:
    document = docx.Document()
    for block in blocks:
        if block == BREAK:
            document.add_page_break()
        elif block.startswith(RENDERED):
            run = document.add_paragraph().add_run(block[len(RENDERED):])
            run._r.insert(0, OxmlElement("w:lastRenderedPageBreak"))
        else:
            document.add_paragraph(block)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _pages(blocks: list[str]) -> dict[int, str]:
    return {p.page_number: p.text for p in extract_bytes(_docx(blocks), "file.docx").pages}


def test_blank_page_keeps_later_page_numbers() -> None:
    pages = _pages(["Cover", BREAK, BREAK, "Body text"])  # cover, blank page, body
    assert pages == {1: "Cover", 2: "", 3: "Body text"}  # before the fix: the body was page 2 of 2


def test_rendered_break_after_a_hard_break_is_the_same_page() -> None:
    pages = _pages(["Cover", BREAK, f"{RENDERED}Body text", "More body"])
    assert pages == {1: "Cover", 2: "Body text\nMore body"}


def test_rendered_break_alone_starts_a_page() -> None:
    pages = _pages(["Page one", f"{RENDERED}Page two", BREAK, BREAK, f"{RENDERED}Page four"])
    assert pages == {1: "Page one", 2: "Page two", 3: "", 4: "Page four"}


def test_trailing_break_adds_no_page() -> None:
    assert _pages(["Only page", BREAK]) == {1: "Only page"}
