"""Reasoning engines: the agent's "thinking" steps behind a single interface.

``LLMReasoningEngine`` uses a configured LLM (Anthropic/OpenAI) with structured outputs.
``ExtractiveReasoningEngine`` (see ``extractive.py``) implements the same contract with
deterministic, clearly-labelled heuristics for demo mode when no API key is configured.
The agent, tools and API are identical in both modes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.agents import prompts
from app.agents.evidence import EvidenceItem, render_evidence
from app.agents.schemas import (
    ClaimVerdict,
    ComparisonResult,
    EvidenceAssessment,
    PlannedSubtask,
    ReportDraft,
    ResearchPlan,
    SummaryResult,
    SynthesizedAnswer,
    VerificationBatch,
)
from app.llm.base import LLMClient, LLMUsage


@dataclass(frozen=True)
class DocInfo:
    id: str
    name: str
    title: str | None
    pages: int


@dataclass(frozen=True)
class HistoryTurn:
    question: str
    answer: str


class ReasoningEngine(Protocol):
    name: str
    is_llm: bool
    usage: LLMUsage

    def plan(self, question: str, mode: str, documents: list[DocInfo], history: list[HistoryTurn],
             max_subtasks: int) -> ResearchPlan: ...

    def assess(self, subtask: PlannedSubtask, evidence: list[EvidenceItem]) -> EvidenceAssessment: ...

    def synthesize(self, question: str, plan: ResearchPlan, evidence: list[EvidenceItem], *, mode: str,
                   comparison: ComparisonResult | None, summary: SummaryResult | None) -> SynthesizedAnswer: ...

    def compare(self, question: str, aspects: list[str], documents: list[DocInfo],
                evidence_by_doc: dict[str, list[EvidenceItem]]) -> ComparisonResult: ...

    def summarize(self, evidence: list[EvidenceItem], focus: str | None, length: str) -> SummaryResult: ...

    def write_report(self, question: str, answer: SynthesizedAnswer, evidence: list[EvidenceItem],
                     comparison: ComparisonResult | None) -> ReportDraft: ...

    def verify(self, claims: list[tuple[str, list[EvidenceItem]]]) -> list[ClaimVerdict] | None: ...


def sanitize_plan(plan: ResearchPlan, question: str, allowed_doc_ids: set[str], max_subtasks: int) -> ResearchPlan:
    """Enforce plan invariants regardless of what the planner produced."""
    seen: set[str] = set()
    subtasks: list[PlannedSubtask] = []
    for i, st in enumerate(plan.subtasks[:max_subtasks], start=1):
        sid = (st.id or "").strip()
        if not sid or sid in seen:  # missing or repeated: take the first free "S<n>"
            n = i
            while f"S{n}" in seen:
                n += 1
            sid = f"S{n}"
        seen.add(sid)
        query = (st.search_query or st.question or question).strip()[:500]
        subtasks.append(PlannedSubtask(
            id=sid, question=(st.question or question).strip()[:500], search_query=query, tool=st.tool,
            rationale=st.rationale[:500], document_ids=[d for d in st.document_ids if d in allowed_doc_ids],
        ))
    if not subtasks:
        subtasks = [PlannedSubtask(id="S1", question=question, search_query=question, tool="document_search",
                                   rationale="Direct retrieval for the question", document_ids=[])]
    return plan.model_copy(update={"subtasks": subtasks,
                                   "comparison_aspects": [a[:200] for a in plan.comparison_aspects[:8]]})


class LLMReasoningEngine:
    is_llm = True

    def __init__(self, client: LLMClient, injection_policy: str = "redact") -> None:
        self.client = client
        self.usage = LLMUsage()
        self.name = f"{client.provider}:{client.model}"
        self._policy = injection_policy

    def _ev(self, items: list[EvidenceItem]) -> str:
        return render_evidence(items, self._policy)

    def plan(self, question: str, mode: str, documents: list[DocInfo], history: list[HistoryTurn],
             max_subtasks: int) -> ResearchPlan:
        docs = "\n".join(f"{d.id} | {d.name} | {d.title or '-'} | {d.pages}" for d in documents[:60]) or "(none)"
        hist = "\n".join(f"Q: {h.question[:300]}\nA: {h.answer[:500]}" for h in history[-3:]) or "(none)"
        prompt = prompts.PLAN_TEMPLATE.format(mode=mode, max_subtasks=max_subtasks, documents=docs,
                                              history=hist, question=question)
        plan = self.client.generate_json(system=prompts.SYSTEM_PLANNER, prompt=prompt, schema=ResearchPlan,
                                         purpose="planning", usage=self.usage, max_tokens=4000)
        return sanitize_plan(plan, question, {d.id for d in documents}, max_subtasks)

    def assess(self, subtask: PlannedSubtask, evidence: list[EvidenceItem]) -> EvidenceAssessment:
        prompt = prompts.ASSESS_TEMPLATE.format(question=subtask.question, query=subtask.search_query,
                                                evidence=self._ev(evidence))
        return self.client.generate_json(system=prompts.SYSTEM_GROUNDING, prompt=prompt, schema=EvidenceAssessment,
                                         purpose="evidence_assessment", usage=self.usage, max_tokens=2000)

    def synthesize(self, question: str, plan: ResearchPlan, evidence: list[EvidenceItem], *, mode: str,
                   comparison: ComparisonResult | None, summary: SummaryResult | None) -> SynthesizedAnswer:
        subtasks = "\n".join(f"- {s.id}: {s.question}" for s in plan.subtasks)
        extra = ""
        if comparison is not None:
            extra += f"\nCross-document comparison (already computed):\n{comparison.model_dump_json()}\n"
        if summary is not None:
            extra += f"\nExecutive summary draft:\n{summary.executive_summary}\n"
        length_hint = ("Be thorough: 300-600 words." if mode == "research" else "Be concise: 80-250 words.")
        prompt = prompts.SYNTHESIZE_TEMPLATE.format(question=question, intent=plan.intent, subtasks=subtasks,
                                                    extra=extra, evidence=self._ev(evidence), length_hint=length_hint)
        return self.client.generate_json(system=prompts.SYSTEM_GROUNDING, prompt=prompt, schema=SynthesizedAnswer,
                                         purpose="answer_generation", usage=self.usage)

    def compare(self, question: str, aspects: list[str], documents: list[DocInfo],
                evidence_by_doc: dict[str, list[EvidenceItem]]) -> ComparisonResult:
        docs = "\n".join(f"- {d.id}: {d.name}" for d in documents)
        grouped = "\n\n".join(
            f"### Document {doc_id}\n{self._ev(items)}" for doc_id, items in evidence_by_doc.items()
        )
        prompt = prompts.COMPARE_TEMPLATE.format(question=question, aspects=", ".join(aspects) or "main findings",
                                                 documents=docs, evidence=grouped)
        return self.client.generate_json(system=prompts.SYSTEM_GROUNDING, prompt=prompt, schema=ComparisonResult,
                                         purpose="comparison", usage=self.usage)

    def summarize(self, evidence: list[EvidenceItem], focus: str | None, length: str) -> SummaryResult:
        paragraphs = {"short": "1", "medium": "2", "long": "3-4"}.get(length, "2")
        prompt = prompts.SUMMARIZE_TEMPLATE.format(focus=f" focusing on: {focus}" if focus else "",
                                                   evidence=self._ev(evidence), length=paragraphs)
        return self.client.generate_json(system=prompts.SYSTEM_GROUNDING, prompt=prompt, schema=SummaryResult,
                                         purpose="summarization", usage=self.usage)

    def write_report(self, question: str, answer: SynthesizedAnswer, evidence: list[EvidenceItem],
                     comparison: ComparisonResult | None) -> ReportDraft:
        extra = f"\nComparison:\n{comparison.model_dump_json()}\n" if comparison else ""
        prompt = prompts.REPORT_TEMPLATE.format(question=question, answer=answer.answer_markdown, extra=extra,
                                                evidence=self._ev(evidence))
        return self.client.generate_json(system=prompts.SYSTEM_GROUNDING, prompt=prompt, schema=ReportDraft,
                                         purpose="report_generation", usage=self.usage)

    def verify(self, claims: list[tuple[str, list[EvidenceItem]]]) -> list[ClaimVerdict] | None:
        if not claims:
            return []
        blocks = []
        for i, (claim, items) in enumerate(claims):
            blocks.append(f"Claim {i}: {claim}\nCited evidence:\n{self._ev(items)}")
        prompt = prompts.VERIFY_TEMPLATE.format(claims="\n\n".join(blocks))
        result = self.client.generate_json(system=prompts.SYSTEM_GROUNDING, prompt=prompt, schema=VerificationBatch,
                                           purpose="verification", usage=self.usage, max_tokens=4000)
        return result.verdicts
