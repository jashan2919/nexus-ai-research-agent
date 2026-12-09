"""Citation renumbering keeps refs held in lists: summary key facts and report findings and contradictions."""

from __future__ import annotations

from types import SimpleNamespace

from app.agents.evidence import EvidencePool
from app.agents.research_agent import AgentConfig, ResearchAgent
from app.agents.schemas import (
    Contradiction,
    KeyPoint,
    ReportDraft,
    ReportSection,
    ResearchPlan,
    SummaryResult,
    SynthesizedAnswer,
)
from app.rag.retriever import RetrievedChunk


class _Recorder:
    def info(self, *_args, **_kwargs) -> None:  # type: ignore[no-untyped-def]
        return None


def _chunk(n: int) -> RetrievedChunk:
    text = f"Fact number {n} about the plant."
    return RetrievedChunk(chunk_id=f"c{n}", document_id=f"d{n}", document_name=f"d{n}.txt", collection_id=None,
                          chunk_index=0, text=text, page_start=1, page_end=1, char_start=0, char_end=len(text),
                          fused_score=0.9)


def _setup(n_items: int):  # type: ignore[no-untyped-def]
    pool = EvidencePool()
    items = [pool.add(_chunk(n), _chunk(n).text, "S1", "q") for n in range(1, n_items + 1)]
    agent = ResearchAgent(SimpleNamespace(pool=pool), None, _Recorder(), AgentConfig())  # type: ignore[arg-type]
    plan = ResearchPlan(intent="x", question_type="summary", subtasks=[], needs_comparison=False,
                        comparison_aspects=[], needs_summary=True)
    answer = SynthesizedAnswer(answer_markdown="Fact one [1].", key_points=[], confidence="high", limitations=[],
                               follow_up_questions=[])
    return agent, plan, answer, items


def _cited_chunk(out, new_ref: int) -> str:  # type: ignore[no-untyped-def]
    return next(c["chunk_id"] for c in out.citations if c["ref"] == new_ref)


def test_summary_key_fact_and_report_contradiction_refs_survive() -> None:
    agent, plan, answer, items = _setup(5)
    summary = SummaryResult(executive_summary="Overview [1].", key_facts=[KeyPoint(statement="Output rose 12%.",
                                                                                     refs=[3])])
    report = ReportDraft(title="t", executive_summary="E [1]", sections=[ReportSection(heading="h",
                                                                                        content_markdown="body [1]")],
                         key_findings=[], limitations=[],
                         contradictions=[Contradiction(description="Audit disagrees.", refs=[4, 5], severity="major")])
    out = agent._finalize("q", plan, answer, items, {}, None, summary, report, None)

    (fact,) = out.summary["key_facts"]
    assert [_cited_chunk(out, r) for r in fact["refs"]] == ["c3"]  # was [] before the fix
    (contradiction,) = out.report.contradictions
    assert sorted(_cited_chunk(out, r) for r in contradiction.refs) == ["c4", "c5"]  # was [] before the fix


def test_report_refs_outside_the_answer_evidence_are_kept() -> None:
    agent, plan, answer, items = _setup(4)
    report = ReportDraft(title="t", executive_summary="E [1]", contradictions=[], limitations=[],
                         sections=[ReportSection(heading="h", content_markdown="Capacity was 48 MW [4].")],
                         key_findings=[KeyPoint(statement="Capacity is 48 MW.", refs=[4])])
    # The answer used items 1-2; the report was shown items 1-4.
    out = agent._finalize("q", plan, answer, items[:2], {}, None, None, report, None, report_refs=[1, 2, 3, 4])

    (finding,) = out.report.key_findings
    assert [_cited_chunk(out, r) for r in finding.refs] == ["c4"]
    assert "[" in out.report.sections[0].content_markdown  # the marker was renumbered, not stripped
