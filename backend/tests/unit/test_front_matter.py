"""Bylines and letterhead lines describe a document; they are not quoted as answers about it."""

from __future__ import annotations

from app.agents.evidence import EvidenceItem
from app.agents.extractive import NOT_FOUND_LEAD, ExtractiveReasoningEngine, _front_matter
from app.agents.reasoning import DocInfo
from app.rag.retriever import RetrievedChunk

BYLINE = "Prepared by the Northwind Harbour Holdings Ltd. engineering office."
LETTERHEAD = "Northwind Harbour Authority, Dredging Contracts Committee Briefing."
REPORT = (
    "Northwind Harbour: Annual Dredging Report 2025\n\n"
    f"{BYLINE} This report was written for the harbour board.\n\n"
    "Overview\n\n"
    "The harbour removed 1.2 million cubic metres of silt from the outer channel in 2025. "
    "Maintenance dredging kept the channel at a depth of 14 metres throughout the year."
)
BRIEFING = (
    "Dredger Charter: Contractor Comparison\n\n"
    f"{LETTERHEAD}\n\n"
    "Evaluation\n\n"
    "Three dredging contractors bid for the 2026 season. The committee recommends Tidewater Marine, "
    "whose bid scored highest on cost and safety."
)


def _chunk(doc: str, text: str, index: int = 0) -> RetrievedChunk:
    return RetrievedChunk(chunk_id=f"{doc}-{index}", document_id=doc, document_name=f"{doc}.txt",
                          collection_id=None, chunk_index=index, text=text, page_start=1, page_end=1,
                          char_start=0, char_end=len(text), fused_score=0.5)


def _answer(question: str, *chunks: RetrievedChunk):  # type: ignore[no-untyped-def]
    evidence = [EvidenceItem(ref=i, chunk=c, text=c.text, score=1.0) for i, c in enumerate(chunks, start=1)]
    engine = ExtractiveReasoningEngine()
    docs = [DocInfo(id=c.document_id, name=c.document_name, title=None, pages=1) for c in chunks]
    plan = engine.plan(question, "auto", docs, [], 5)
    return engine.synthesize(question, plan, evidence, mode="auto", comparison=None, summary=None)


def test_a_byline_does_not_answer_a_question_about_the_company_it_names() -> None:
    # The byline shares "Northwind Harbour Holdings Ltd." with the question and nothing else does:
    # before the fix it was quoted as the answer, with medium confidence.
    answer = _answer("Who is the chief executive of Northwind Harbour Holdings Ltd.?",
                     _chunk("dredging_report_2025", REPORT))
    assert NOT_FOUND_LEAD in answer.answer_markdown
    assert BYLINE not in answer.answer_markdown
    assert "written for the harbour board" not in answer.answer_markdown
    assert answer.confidence == "low"


def test_a_question_about_who_wrote_the_document_is_answered_from_the_byline() -> None:
    answer = _answer("Who prepared the Northwind Harbour dredging report?", _chunk("dredging_report_2025", REPORT))
    assert NOT_FOUND_LEAD not in answer.answer_markdown
    assert BYLINE in answer.answer_markdown


def test_a_letterhead_line_is_not_quoted_in_place_of_the_body() -> None:
    answer = _answer("Which dredging contractor did the Northwind Harbour Authority committee recommend?",
                     _chunk("dredger_charter", BRIEFING))
    body = answer.answer_markdown.split("\n\n")[1]
    assert body.startswith("The committee recommends Tidewater Marine")
    assert LETTERHEAD not in answer.answer_markdown


def test_only_the_lead_block_is_checked_for_letterheads_and_long_sentences_are_not_bylines() -> None:
    later = ("Board Members\n\nBoard members: Jane Doe, John Smith.\n\n"
             "Prepared for the worst, the harbour stocked spare pumps, two backup generators and enough fuel "
             "for a month of dredging, which the board approved after the storms of the previous winter.")
    assert _front_matter(_chunk("minutes", later, index=3)) == []
    assert _front_matter(_chunk("dredging_report_2025", REPORT)) == [
        BYLINE, "This report was written for the harbour board."]
    assert _front_matter(_chunk("dredger_charter", BRIEFING)) == [LETTERHEAD]


def test_a_summary_leaves_out_the_byline() -> None:
    chunk = _chunk("dredging_report_2025", REPORT)
    summary = ExtractiveReasoningEngine().summarize(
        [EvidenceItem(ref=1, chunk=chunk, text=chunk.text, score=1.0)], None, "short")
    assert "Prepared by" not in summary.executive_summary
    assert "1.2 million cubic metres" in summary.executive_summary
