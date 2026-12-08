"""Structured outputs produced by the reasoning engine (LLM or extractive).

These models double as the JSON Schemas sent to the provider's structured-output
mode, so every field is required (nullable where optional) and there are no
free-form dictionaries.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

QuestionType = Literal["factual", "comparison", "summary", "analytical", "exploratory"]
SearchToolName = Literal["document_search", "semantic_search", "keyword_search"]
Confidence = Literal["high", "medium", "low"]


class PlannedSubtask(BaseModel):
    id: str = Field(description="Short id such as S1, S2")
    question: str = Field(description="A focused sub-question that can be answered from the documents")
    search_query: str = Field(description="Search query to retrieve evidence for this sub-question")
    tool: SearchToolName = Field(description="document_search (hybrid, default), semantic_search for "
                                             "conceptual/paraphrased queries, keyword_search for exact terms, "
                                             "names, codes and figures")
    rationale: str = Field(description="Why this sub-question and tool are needed")
    document_ids: list[str] = Field(description="Restrict to these document ids; empty list means all in scope")


class ResearchPlan(BaseModel):
    intent: str = Field(description="One sentence restating what the user wants to learn")
    question_type: QuestionType
    subtasks: list[PlannedSubtask]
    needs_comparison: bool = Field(description="True when the user asks to compare documents or sources")
    comparison_aspects: list[str] = Field(description="Aspects to compare across documents (empty if none)")
    needs_summary: bool = Field(description="True when an executive summary of documents is requested")


class EvidenceAssessment(BaseModel):
    sufficient: bool
    relevant_refs: list[int]
    missing_information: list[str]
    follow_up_query: str | None
    follow_up_tool: SearchToolName | None
    reasoning: str


class KeyPoint(BaseModel):
    statement: str
    refs: list[int]


class SynthesizedAnswer(BaseModel):
    answer_markdown: str = Field(description="The answer in Markdown with [n] citations after each claim")
    key_points: list[KeyPoint]
    confidence: Confidence
    limitations: list[str]
    follow_up_questions: list[str]


class ComparisonPosition(BaseModel):
    document_id: str
    document_name: str
    position: str
    refs: list[int]


class ComparisonAspect(BaseModel):
    aspect: str
    positions: list[ComparisonPosition]
    agreement: Literal["agree", "differ", "partial", "insufficient"]


class Contradiction(BaseModel):
    description: str
    refs: list[int]
    severity: Literal["minor", "major"]


class ComparisonResult(BaseModel):
    summary: str
    aspects: list[ComparisonAspect]
    contradictions: list[Contradiction]


class SummaryResult(BaseModel):
    executive_summary: str
    key_facts: list[KeyPoint]


class ReportSection(BaseModel):
    heading: str
    content_markdown: str


class ReportDraft(BaseModel):
    title: str
    executive_summary: str
    sections: list[ReportSection]
    key_findings: list[KeyPoint]
    contradictions: list[Contradiction]
    limitations: list[str]


class ClaimVerdict(BaseModel):
    claim_index: int
    verdict: Literal["supported", "partially_supported", "unsupported"]
    explanation: str


class VerificationBatch(BaseModel):
    verdicts: list[ClaimVerdict]
