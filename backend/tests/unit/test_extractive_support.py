"""The demo engine answers only what the evidence supports, and says so when it does not."""

from __future__ import annotations

from app.agents.evidence import EvidenceItem
from app.agents.extractive import NOT_FOUND_LEAD, ExtractiveReasoningEngine, _evidence_sentences
from app.agents.reasoning import DocInfo
from app.rag.retriever import RetrievedChunk
from app.tools.source_verification import extract_claims


def _ev(ref: int, doc: str, text: str) -> EvidenceItem:
    chunk = RetrievedChunk(chunk_id=f"c{ref}", document_id=doc, document_name=f"{doc}.txt", collection_id=None,
                           chunk_index=0, text=text, page_start=1, page_end=1, char_start=0, char_end=len(text),
                           fused_score=0.5)
    return EvidenceItem(ref=ref, chunk=chunk, text=text, score=1.0)


def _answer(question: str, *evidence: EvidenceItem):  # type: ignore[no-untyped-def]
    engine = ExtractiveReasoningEngine()
    docs = [DocInfo(id=d, name=f"{d}.txt", title=None, pages=1) for d in dict.fromkeys(e.chunk.document_id
                                                                                        for e in evidence)]
    plan = engine.plan(question, "auto", docs, [], 5)
    return engine.synthesize(question, plan, list(evidence), mode="auto", comparison=None, summary=None)


POLICY = _ev(1, "remote_work_policy",
             "Eligible employees may work remotely for up to three days per week.\n\n"
             "A one-time home office stipend of 600 euros is available for furniture.")
BATTERY = _ev(2, "annual_report",
              "The battery entered commercial operation on 2 April 2024. Round-trip efficiency measured over "
              "the first six months of operation was 86.4 percent.")


def test_a_question_the_documents_do_not_answer_gets_a_clear_not_found() -> None:
    answer = _answer("How many weeks of parental leave does the company offer?", POLICY)
    # A call-out, like the demo banner: the system speaking, so claim checks do not score it ...
    assert answer.answer_markdown.split("\n\n")[1].startswith(f"> {NOT_FOUND_LEAD}")
    # ... while every related passage is still a cited claim.
    claims = extract_claims(answer.answer_markdown)
    assert claims and all(refs for _, refs in claims)
    assert not any("No direct answer" in text for text, _ in claims)
    assert "“parental”" in answer.answer_markdown  # names what is missing, in the question's own words
    assert "related context; the demo engine could not confirm that they answer it" in answer.answer_markdown
    assert answer.confidence == "low"
    assert answer.key_points == []  # related passages are not findings
    assert any(lim.startswith("No direct answer found for") for lim in answer.limitations)


def test_a_supported_question_is_answered_without_the_not_found_lead() -> None:
    answer = _answer("How large is the one-time home office stipend?", POLICY)
    assert NOT_FOUND_LEAD not in answer.answer_markdown
    assert "600 euros" in answer.answer_markdown.split("\n\n")[1]
    assert answer.confidence == "medium"  # one document: no corroboration, so not "high"


def test_the_year_in_the_question_must_appear_in_the_quoted_passage() -> None:
    wrong_year = _answer("What round-trip efficiency did the battery achieve in 2023?", BATTERY)
    assert NOT_FOUND_LEAD in wrong_year.answer_markdown and "“2023”" in wrong_year.answer_markdown
    assert wrong_year.confidence == "low"
    right_year = _answer("What round-trip efficiency did the battery achieve in 2024?", BATTERY)
    assert NOT_FOUND_LEAD not in right_year.answer_markdown and "86.4 percent" in right_year.answer_markdown


def test_a_quantity_question_leads_with_the_sentence_that_states_a_figure() -> None:
    audit = _ev(3, "audit", "Include auxiliary loads when reporting battery round-trip efficiency. Battery "
                            "records indicate a round-trip efficiency of 84.1 percent.")
    answer = _answer("What round-trip efficiency did the audit measure?", audit)
    body = answer.answer_markdown.split("\n\n")[1]
    assert body.startswith("Battery records indicate a round-trip efficiency of 84.1 percent.")


def test_a_quantity_question_is_not_answered_by_sentences_without_a_figure() -> None:
    staff = _ev(4, "handbook", "Employees of Ardent Logistics may work remotely after probation. Employees of "
                               "Ardent Logistics receive a laptop and a headset.")
    answer = _answer("How many employees does Ardent Logistics have?", staff)
    assert NOT_FOUND_LEAD in answer.answer_markdown and "states a figure" in answer.answer_markdown
    assert answer.confidence == "low"


def test_the_answer_continues_in_the_paragraph_that_introduced_it() -> None:
    trial = _ev(5, "trial", "This was a randomised, double-blind Phase II trial conducted at 34 sites. A total of "
                            "412 adults were randomised to two doses or placebo.\n\n"
                            "The Phase III programme is expected to enrol approximately 1,500 patients.")
    answer = _answer("How many patients were randomised in the Phase II trial?", trial)
    assert "412 adults" in answer.answer_markdown


def test_a_heading_line_is_not_glued_to_the_sentence_below_it() -> None:
    assert _evidence_sentences("Section 2: Storage\nThe facility installed 312 MWh of storage in 2025.") == [
        "The facility installed 312 MWh of storage in 2025."]
    # A wrapped line that merely looks like a title is part of its sentence and is kept.
    assert _evidence_sentences("Power was exported to the\nRegional Grid\noperator in 2024.") == [
        "Power was exported to the Regional Grid operator in 2024."]


def test_source_footnote_markers_never_become_citations() -> None:
    """A source's own "[2]" must not be read as a reference to evidence item 2 (another document)."""
    from app.agents.evidence import render_evidence

    paper = _ev(1, "paper", "The plant exported 96,400 MWh to the grid in 2024 [2]. "
                            "Output was limited by curtailment in spring.")
    cafeteria = _ev(2, "unrelated", "The cafeteria menu changes weekly and features local produce from farms.")
    answer = _answer("How much electricity did the plant export to the grid in 2024?", paper, cafeteria)
    assert "96,400 MWh" in answer.answer_markdown
    cited = {r for _, refs in extract_claims(answer.answer_markdown) for r in refs}
    assert cited == {1}, answer.answer_markdown
    assert "2024 [2]" not in render_evidence([paper], "redact")  # the model never sees it either
