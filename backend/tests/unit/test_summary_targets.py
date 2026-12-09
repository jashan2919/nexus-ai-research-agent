"""A summary of one subject summarises that subject's documents, not the whole library."""

from __future__ import annotations

from app.agents.evidence import EvidenceItem
from app.agents.extractive import ExtractiveReasoningEngine
from app.agents.research_agent import summary_targets
from app.rag.retriever import RetrievedChunk


def _ev(ref: int, doc: str, text: str) -> EvidenceItem:
    chunk = RetrievedChunk(chunk_id=f"c{ref}", document_id=doc, document_name=f"{doc}.txt", collection_id=None,
                           chunk_index=0, text=text, page_start=1, page_end=1, char_start=0, char_end=len(text),
                           fused_score=0.5)
    return EvidenceItem(ref=ref, chunk=chunk, text=text, score=1.0)


TRIAL = _ev(1, "trial", "NTX-401 is an oral drug for migraine prevention. The Phase II trial enrolled 412 adults "
                        "at 34 sites.")
REPORT = _ev(2, "report", "The plant exported 96,400 MWh in 2024. A trial of robotic cleaners began in March.")
POLICY = _ev(3, "policy", "Employees may work remotely for up to three days per week.")
POOL = [TRIAL, REPORT, POLICY]
NAMES = {"trial": "ntx401_phase2_trial_summary.txt", "report": "helios_ridge_annual_report_2024.txt",
         "policy": "ardent_remote_work_policy_v3.txt"}


def test_a_rare_identifier_points_the_summary_at_its_document() -> None:
    # "trial" also appears in the solar report; "NTX-401" and "Phase II" do not, and they decide.
    assert summary_targets("Summarize the NTX-401 Phase II trial.", POOL, NAMES) == ["trial"]


def test_a_general_request_summarises_everything_in_scope() -> None:
    assert summary_targets("Summarize all my documents", POOL, NAMES) == []
    assert summary_targets("Give me an overview of the main points", POOL, NAMES) == []


def test_a_document_named_by_its_file_name_is_chosen() -> None:
    assert summary_targets("Summarize the Helios Ridge annual report", POOL, NAMES) == ["report"]


def test_a_word_every_document_shares_selects_nothing() -> None:
    shared = [_ev(i, d, f"Results for 2024. {text}") for i, (d, text) in enumerate(
        [("a", "Sales grew."), ("b", "Costs fell."), ("c", "Staff left.")], start=1)]
    assert summary_targets("Summarize the 2024 results", shared, {"a": "a.txt", "b": "b.txt", "c": "c.txt"}) == []


def test_boilerplate_repeated_across_documents_is_left_out_of_summaries() -> None:
    disclaimer = "Synthetic document authored for the evaluation set; all names and figures are fictional."
    a = _ev(1, "a", f"{disclaimer} The plant exported 96,400 MWh of electricity to the regional grid in 2024.")
    b = _ev(2, "b", f"{disclaimer} The trial enrolled 412 adults with episodic migraine at 34 sites.")
    summary = ExtractiveReasoningEngine().summarize([a, b], None, "medium")
    assert "Synthetic document" not in summary.executive_summary
    assert "96,400 MWh" in summary.executive_summary and "412 adults" in summary.executive_summary
