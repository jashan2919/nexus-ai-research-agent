"""ReportGenerationTool: turn grounded findings into a structured, cited research report."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.agents.schemas import ComparisonResult, ReportDraft, SynthesizedAnswer
from app.tools.base import Tool, ToolContext, ToolError


class ReportInput(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    answer: SynthesizedAnswer
    comparison: ComparisonResult | None = None
    document_ids: list[str] = Field(default_factory=list, max_length=50,
                                    description="Documents the answer focused on; empty means every document")


class ReportOutput(BaseModel):
    draft: ReportDraft
    evidence_refs: list[int]


class ReportGenerationTool(Tool[ReportInput, ReportOutput]):
    name = "report_generation"
    description = "Write a structured research report (title, executive summary, sections, findings, caveats)."
    input_model = ReportInput
    output_model = ReportOutput
    phase = "report"

    def run(self, args: ReportInput, ctx: ToolContext) -> ReportOutput:
        # Same selection as the answer (same focus documents), so the report cites what the answer cites.
        evidence = ctx.pool.select(ctx.container.settings.context_token_budget,
                                   subtask_ids=ctx.state.get("subtask_ids"), document_ids=args.document_ids or None)
        if not evidence:
            raise ToolError("No evidence available to build a report")
        draft = ctx.engine.write_report(args.question, args.answer, evidence, args.comparison)
        shown = {e.ref for e in evidence}  # the engine may only cite what it was given
        for kp in draft.key_findings:
            kp.refs = [r for r in kp.refs if r in shown]
        for con in draft.contradictions:
            con.refs = [r for r in con.refs if r in shown]
        return ReportOutput(draft=draft, evidence_refs=sorted(shown))

    def summarize(self, output: ReportOutput) -> dict[str, Any]:
        return {"title": output.draft.title, "sections": [s.heading for s in output.draft.sections],
                "key_findings": len(output.draft.key_findings), "evidence_items": len(output.evidence_refs)}
