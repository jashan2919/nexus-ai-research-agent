"""The autonomous research agent.

Control flow is owned by code (a bounded state machine); the reasoning engine decides
*what* to do inside each step, and every action goes through the ``ToolExecutor``:

    plan → decompose → for each subtask: select tool → retrieve → assess evidence
         → (missing evidence? follow-up retrieval, bounded) → compare documents (if needed)
         → summarize (if needed) → generate answer → verify sources → (report) → finalize citations

Bounded loops (max subtasks, max follow-ups, retries) guarantee termination and a
predictable cost envelope; each step is recorded for the live execution timeline.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any

from app.agents.events import EventRecorder
from app.agents.evidence import EvidenceItem, finalize_citations, remap_refs
from app.agents.reasoning import HistoryTurn
from app.agents.schemas import (
    ComparisonResult,
    EvidenceAssessment,
    KeyPoint,
    ReportDraft,
    ResearchPlan,
    SummaryResult,
    SynthesizedAnswer,
)
from app.llm.base import LLMError
from app.rag.text import content_terms, count_noun, name_terms, truncate
from app.tools.base import ToolContext, ToolExecutor

logger = logging.getLogger(__name__)

COMPARISON_RELEVANCE_RATIO = 0.6
SUMMARY_TARGET_RATIO = 0.6

# Words that ask for a summary or refer to the material in general ("Summarize all my documents"),
# as opposed to words that say what the summary is about.
_SUMMARY_REQUEST_TERMS = frozenset(content_terms(
    "summarize summarise summary summaries summarizing overview overviews main key points themes theme "
    "highlights executive brief briefly short document documents file files everything all whole entire "
    "give provide write tell describe explain about please"))


def named_documents(question: str, names: dict[str, str]) -> list[str]:
    """Ids of documents the question refers to by name, best match first.

    A document counts as named when at least half of its file-name terms appear in the question
    ("Helios Ridge annual report" names helios_ridge_annual_report_2024.txt). A single shared word,
    such as a topic that also appears in an unrelated file name, is not enough unless the name has
    only one or two terms.
    """
    q_terms = set(content_terms(question))
    scored: list[tuple[float, str]] = []
    for doc_id, name in names.items():
        terms = name_terms(name)
        matched = len(terms & q_terms)
        if terms and matched and matched / len(terms) >= 0.5:
            scored.append((matched / len(terms), doc_id))
    scored.sort(key=lambda s: -s[0])
    return [doc_id for _, doc_id in scored]

def summary_targets(question: str, items: list[EvidenceItem], names: dict[str, str]) -> list[str]:
    """Documents a summary request is about ("Summarize the NTX-401 Phase II trial"), best first.

    Returns [] when the request is general ("Summarize my documents") or no document stands out,
    which means: summarise everything in scope. A document named in the question wins outright.
    Otherwise each document that retrieval surfaced is scored by the share of the question's
    distinctive terms found in its retrieved text or file name, each term weighted by inverse
    document frequency over those documents, so a rare identifier ("NTX-401") counts for far more
    than a word many documents share ("trial", "2024").
    """
    named = named_documents(question, names)
    if named:
        return named
    terms = set(content_terms(question)) - _SUMMARY_REQUEST_TERMS
    doc_terms: dict[str, set[str]] = {}
    for item in items:
        doc_id = item.chunk.document_id
        if doc_id not in doc_terms:
            doc_terms[doc_id] = set(name_terms(names.get(doc_id, item.chunk.document_name)))
        doc_terms[doc_id].update(content_terms(item.text))
    if not terms or len(doc_terms) < 2:
        return []
    n = len(doc_terms)
    df = {t: sum(1 for found in doc_terms.values() if t in found) for t in terms}
    weights = {t: math.log(1 + n / df[t]) for t in terms if df[t]}
    total = sum(weights.values())
    if not total:
        return []
    scores = {d: sum(w for t, w in weights.items() if t in found) / total for d, found in doc_terms.items()}
    top = max(scores.values())
    chosen = [d for d, sc in sorted(scores.items(), key=lambda kv: -kv[1]) if sc >= SUMMARY_TARGET_RATIO * top]
    return chosen if top >= 0.5 and len(chosen) < n else []


NO_EVIDENCE_ANSWER = (
    "I could not find information that answers this question in the documents in scope. "
    "Try rephrasing the question, widening the document selection, or uploading a source that covers it."
)


class AgentError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.user_message = message


class RunCancelled(Exception):
    pass


@dataclass
class AgentConfig:
    mode: str = "auto"
    max_subtasks: int = 5
    max_followups: int = 2
    verify_with_llm: bool = False
    context_token_budget: int = 3500


@dataclass
class AgentOutcome:
    answer_markdown: str
    key_points: list[KeyPoint]
    confidence: str
    limitations: list[str]
    follow_up_questions: list[str]
    citations: list[dict[str, Any]]
    plan: ResearchPlan
    assessments: dict[str, dict[str, Any]] = field(default_factory=dict)
    comparison: dict[str, Any] | None = None
    summary: dict[str, Any] | None = None
    report: ReportDraft | None = None
    verification: dict[str, Any] | None = None
    support_score: float | None = None
    evidence_count: int = 0
    sources: list[dict[str, Any]] = field(default_factory=list)


_DOWNGRADE = {"high": "medium", "medium": "low", "low": "low"}


class ResearchAgent:
    def __init__(self, ctx: ToolContext, executor: ToolExecutor, recorder: EventRecorder,
                 config: AgentConfig) -> None:
        self.ctx = ctx
        self.executor = executor
        self.recorder = recorder
        self.config = config
        self._verification_failed = False

    def _check_cancelled(self) -> None:
        if self.recorder.is_cancelled():
            raise RunCancelled()

    # ------------------------------------------------------------------ main loop
    def run(self, question: str, history: list[HistoryTurn]) -> AgentOutcome:
        ctx, rec, cfg = self.ctx, self.recorder, self.config
        documents = list(ctx.documents.values())
        if not documents:
            raise AgentError("There are no indexed documents in the selected scope. Upload documents and wait "
                             "for indexing to finish before starting research.")

        # 1. Planning ------------------------------------------------------------
        with rec.step("planning", "Understanding the question and planning the research") as step:
            plan = ctx.engine.plan(question, cfg.mode, documents, history, cfg.max_subtasks)
            if cfg.mode == "compare":
                plan.needs_comparison = len(documents) >= 2
            if cfg.mode == "summarize":
                plan.needs_summary = True
            step.detail.update({"engine": ctx.engine.name, "intent": plan.intent,
                                "question_type": plan.question_type, "needs_comparison": plan.needs_comparison,
                                "needs_summary": plan.needs_summary, "documents_in_scope": len(documents)})
            article = "an" if plan.question_type[:1] in "aeiou" else "a"
            step.title = f"Planned {article} {plan.question_type} investigation"

        # 2. Decomposition ---------------------------------------------------------
        rec.info("decomposition", f"Decomposed into {count_noun(len(plan.subtasks), 'sub-question')}",
                 status="completed",
                 detail={"subtasks": [{"id": s.id, "question": s.question, "tool": s.tool,
                                       "query": s.search_query, "rationale": s.rationale} for s in plan.subtasks],
                         "comparison_aspects": plan.comparison_aspects})
        ctx.state["subtask_ids"] = [s.id for s in plan.subtasks]

        # 3. Retrieval + evidence analysis per subtask ---------------------------
        assessments: dict[str, dict[str, Any]] = {}
        for st in plan.subtasks:
            self._check_cancelled()
            ctx.current_subtask = st.id
            rec.info("tool_selection", f"{st.id}: selected {st.tool}", tool=st.tool, status="completed",
                     detail={"subtask": st.question, "query": st.search_query, "rationale": st.rationale,
                             "documents": st.document_ids})
            self.executor.execute(st.tool, {"query": st.search_query, "document_ids": st.document_ids}, ctx,
                                  title=f"{st.id}: {st.tool} — “{truncate(st.search_query, 80)}”")
            followups = 0
            last_tool = st.tool
            tried = {(st.tool, " ".join(st.search_query.lower().split()))}
            assessment: EvidenceAssessment | None = None
            while True:
                items = ctx.pool.for_subtask(st.id)[:6]
                assessment = self._assess(st, items)
                if assessment is None or assessment.sufficient or followups >= cfg.max_followups \
                        or not assessment.follow_up_query:
                    break
                followups += 1
                tool = assessment.follow_up_tool or ("keyword_search" if last_tool != "keyword_search"
                                                     else "semantic_search")
                attempt = (tool, " ".join(assessment.follow_up_query.lower().split()))
                if attempt in tried:
                    break  # repeating a search already run cannot find anything new
                tried.add(attempt)
                rec.info("analysis", f"{st.id}: evidence incomplete — follow-up retrieval #{followups}",
                         status="info", detail={"missing": assessment.missing_information,
                                                "follow_up_query": assessment.follow_up_query, "tool": tool})
                follow_title = f"{st.id}: follow-up {tool} — “{truncate(assessment.follow_up_query, 70)}”"
                self.executor.execute(tool, {"query": assessment.follow_up_query, "document_ids": st.document_ids},
                                      ctx, title=follow_title)
                last_tool = tool
            assessments[st.id] = {
                "sufficient": bool(assessment and assessment.sufficient),
                "followups": followups,
                "evidence": len(ctx.pool.for_subtask(st.id)),
                "missing": assessment.missing_information if assessment else [],
            }

        # 4. Cross-document comparison ------------------------------------------
        comparison: ComparisonResult | None = None
        if plan.needs_comparison:
            self._check_cancelled()
            comparison = self._compare(question, plan)

        # 5. Summary --------------------------------------------------------------
        summary: SummaryResult | None = None
        focus_docs: list[str] = []
        if plan.needs_summary:
            self._check_cancelled()
            ctx.current_subtask = "summary"
            requested = list(ctx.documents) if ctx.restrict_to_documents else []
            if not requested:
                # "Summarize the NTX-401 trial" is about one document, not the whole library.
                focus_docs = summary_targets(question, ctx.pool.items(),
                                             {d: info.name for d, info in ctx.documents.items()})[:10]
                if focus_docs:
                    rec.info("summarization", f"Summary focused on {count_noun(len(focus_docs), 'document')} "
                             "the question is about", detail={"documents": [ctx.documents[d].name for d in focus_docs
                                                                            if d in ctx.documents]})
            result = self.executor.execute("summarization", {
                "document_ids": (requested or focus_docs)[:10], "focus": None if cfg.mode == "summarize" else question,
                "length": "long" if cfg.mode == "research" else "medium"}, ctx, title="Summarizing documents")
            summary = result.output.summary if result.success and result.output else None

        # 6. Answer generation ----------------------------------------------------
        self._check_cancelled()
        evidence = ctx.pool.select(cfg.context_token_budget, subtask_ids=ctx.state["subtask_ids"],
                                   document_ids=focus_docs or None)
        if not evidence:
            rec.info("generation", "No relevant evidence found — returning an explicit no-answer", status="completed")
            answer = SynthesizedAnswer(answer_markdown=NO_EVIDENCE_ANSWER, key_points=[], confidence="low",
                                       limitations=["No retrieved passage was relevant to the question."],
                                       follow_up_questions=[])
        else:
            with rec.step("generation", "Generating an evidence-grounded answer",
                          detail={"evidence_items": len(evidence), "engine": ctx.engine.name}) as step:
                answer = ctx.engine.synthesize(question, plan, evidence, mode=cfg.mode, comparison=comparison,
                                               summary=summary)
                step.detail.update({"confidence": answer.confidence, "key_points": len(answer.key_points)})

        # 7. Source verification (on original evidence refs) -------------------
        verification = None
        if evidence:
            self._check_cancelled()
            ctx.current_subtask = None
            ver = self.executor.execute("source_verification", {"answer_markdown": answer.answer_markdown,
                                                                 "use_llm": cfg.verify_with_llm}, ctx,
                                        title="Verifying claims against cited sources")
            verification = ver.output if ver.success else None
            self._verification_failed = not ver.success

        # 8. Report (research mode) -------------------------------------------------
        report: ReportDraft | None = None
        report_refs: list[int] = []
        if cfg.mode == "research" and evidence:
            self._check_cancelled()
            res = self.executor.execute("report_generation", {
                "question": question, "answer": answer.model_dump(),
                "comparison": comparison.model_dump() if comparison else None, "document_ids": focus_docs}, ctx,
                title="Drafting structured research report")
            if res.success and res.output:
                report, report_refs = res.output.draft, res.output.evidence_refs

        # 9. Finalize citations -------------------------------------------------------
        return self._finalize(question, plan, answer, evidence, assessments, comparison, summary, report,
                              verification, report_refs=report_refs)

    # -------------------------------------------------------------------- helpers
    def _assess(self, subtask: Any, items: list[EvidenceItem]) -> EvidenceAssessment | None:
        try:
            with self.recorder.step("analysis", f"{subtask.id}: analyzing evidence sufficiency",
                                    detail={"evidence_items": len(items)}) as step:
                assessment = self.ctx.engine.assess(subtask, items)
                step.detail.update({"sufficient": assessment.sufficient,
                                    "missing": assessment.missing_information,
                                    "reasoning": truncate(assessment.reasoning, 300),
                                    "relevant_refs": assessment.relevant_refs})
                step.title = (f"{subtask.id}: evidence sufficient" if assessment.sufficient
                              else f"{subtask.id}: evidence incomplete")
            return assessment
        except LLMError as exc:
            logger.warning("assessment_failed", extra={"error_type": type(exc).__name__})
            return None

    def _compare(self, question: str, plan: ResearchPlan) -> ComparisonResult | None:
        ctx = self.ctx
        named = named_documents(question, {d: info.name for d, info in ctx.documents.items()})
        if ctx.restrict_to_documents:
            doc_ids = list(ctx.documents)[:5]
        elif len(named) >= 2:
            # The question names the documents to compare ("the annual report and the audit"):
            # compare exactly those, even if retrieval also surfaced other documents on the topic.
            doc_ids = named[:5]
        else:
            # Compare the documents that are genuinely relevant: rank by each document's best
            # evidence score and drop those far below the strongest one (a top-k retrieval
            # over a small library always returns *something* from unrelated documents).
            best: dict[str, float] = {}
            for item in ctx.pool.items():
                doc_id = item.chunk.document_id
                best[doc_id] = max(best.get(doc_id, 0.0), item.score)
            top = max(best.values(), default=0.0)
            ranked = sorted(best.items(), key=lambda kv: -kv[1])
            doc_ids = [d for d, s in ranked if top > 0 and s >= COMPARISON_RELEVANCE_RATIO * top][:4]
        if len(doc_ids) < 2:
            self.recorder.info("comparison", "Skipped comparison: fewer than two documents contain relevant "
                               "evidence", status="info")
            return None
        ctx.current_subtask = "compare"
        res = self.executor.execute("document_comparison", {
            "question": question, "document_ids": doc_ids, "aspects": plan.comparison_aspects[:5]}, ctx,
            title=f"Comparing {len(doc_ids)} documents")
        return res.output.result if res.success and res.output else None

    def _finalize(self, question: str, plan: ResearchPlan, answer: SynthesizedAnswer, evidence: list[EvidenceItem],
                  assessments: dict[str, dict[str, Any]], comparison: ComparisonResult | None,
                  summary: SummaryResult | None, report: ReportDraft | None, verification: Any,
                  report_refs: list[int] | None = None) -> AgentOutcome:
        by_ref = self.ctx.pool.by_ref()
        allowed = {e.ref for e in evidence} | set(report_refs or [])
        if comparison:
            allowed |= {r for a in comparison.aspects for p in a.positions for r in p.refs}
            allowed |= {r for c in comparison.contradictions for r in c.refs}
        if summary:
            allowed |= {r for k in summary.key_facts for r in k.refs}
        evidence_map = {r: by_ref[r] for r in allowed if r in by_ref}

        extra: list[str] = []
        if comparison:
            extra += [comparison.summary] + [p.position for a in comparison.aspects for p in a.positions]
            extra += ["".join(f"[{r}]" for r in p.refs) for a in comparison.aspects for p in a.positions]
            extra += [c.description + "".join(f"[{r}]" for r in c.refs) for c in comparison.contradictions]
        # Refs held in lists (not as markers in text) must be registered too, or renumbering drops them.
        if summary:
            extra += [summary.executive_summary]
            extra += [k.statement + "".join(f"[{r}]" for r in k.refs) for k in summary.key_facts]
        if report:
            extra += [report.executive_summary] + [s.content_markdown for s in report.sections]
            extra += [k.statement + "".join(f"[{r}]" for r in k.refs) for k in report.key_findings]
            extra += [c.description + "".join(f"[{r}]" for r in c.refs) for c in report.contradictions]

        cit = finalize_citations(answer.answer_markdown, answer.key_points, evidence_map, extra_texts=extra)
        mapping = cit.mapping

        def remap_list(refs: list[int]) -> list[int]:
            return sorted({mapping[r] for r in refs if r in mapping})

        comparison_out = None
        if comparison:
            data = comparison.model_copy(deep=True)
            data.summary = remap_refs(data.summary, mapping)
            for a in data.aspects:
                for p in a.positions:
                    p.position, p.refs = remap_refs(p.position, mapping), remap_list(p.refs)
            for c in data.contradictions:
                c.description, c.refs = remap_refs(c.description, mapping), remap_list(c.refs)
            comparison_out = data.model_dump()
        summary_out = None
        if summary:
            s = summary.model_copy(deep=True)
            s.executive_summary = remap_refs(s.executive_summary, mapping)
            for k in s.key_facts:
                k.statement, k.refs = remap_refs(k.statement, mapping), remap_list(k.refs)
            summary_out = s.model_dump()
        report_out = None
        if report:
            r = report.model_copy(deep=True)
            r.executive_summary = remap_refs(r.executive_summary, mapping)
            for sec in r.sections:
                sec.content_markdown = remap_refs(sec.content_markdown, mapping)
            for k in r.key_findings:
                k.statement, k.refs = remap_refs(k.statement, mapping), remap_list(k.refs)
            for con in r.contradictions:
                con.description, con.refs = remap_refs(con.description, mapping), remap_list(con.refs)
            report_out = r

        limitations = list(dict.fromkeys(answer.limitations))
        confidence = answer.confidence
        verification_out = None
        support_score = None
        if verification is not None:
            for claim in verification.claims:
                claim.refs = remap_list(claim.refs)
            verification_out = verification.model_dump()
            support_score = verification.support_score
            if verification.unsupported:
                limitations.append(f"{count_noun(verification.unsupported, 'claim')} could not be verified against "
                                   f"the cited source text.")
            if verification.uncited:
                limitations.append(f"{count_noun(verification.uncited, 'factual-looking sentence')} "
                                   f"{'carries' if verification.uncited == 1 else 'carry'} no citation.")
            judged = verification.supported + verification.partially_supported + verification.unsupported
            if (support_score is not None and support_score < 0.4) or \
                    (judged and verification.unsupported / judged > 1 / 3):
                confidence = _DOWNGRADE[confidence]
            if verification.llm_review == "failed":
                limitations.append("The model review of doubtful claims failed, so their verdicts come from the "
                                   "lexical and semantic check only.")
                confidence = _DOWNGRADE[confidence]
        elif self._verification_failed:
            # Fail closed: an answer whose citations could not be checked is never presented as confident.
            limitations.append("The claims could not be checked against their sources because verification "
                               "failed. Read the cited passages before relying on this answer.")
            confidence = "low"
        if cit.invalid_refs:
            limitations.append(f"Removed {count_noun(len(cit.invalid_refs), 'citation')} that did not match "
                               f"retrieved evidence.")
            confidence = _DOWNGRADE[confidence]
        if not cit.citations and answer.answer_markdown != NO_EVIDENCE_ANSWER:
            confidence = "low"

        sources: dict[str, dict[str, Any]] = {}
        for c in cit.citations:
            src = sources.setdefault(c["document_id"], {"document_id": c["document_id"],
                                                        "document_name": c["document_name"], "refs": []})
            src["refs"].append(c["ref"])

        self.recorder.info("final", "Research complete", status="completed", detail={
            "confidence": confidence, "citations": len(cit.citations), "sources": len(sources),
            "support_score": support_score, "evidence_pool": len(self.ctx.pool),
            "invalid_citations_removed": cit.invalid_refs})
        return AgentOutcome(
            answer_markdown=cit.answer_markdown, key_points=cit.key_points, confidence=confidence,
            limitations=limitations, follow_up_questions=answer.follow_up_questions[:5], citations=cit.citations,
            plan=plan, assessments=assessments, comparison=comparison_out, summary=summary_out, report=report_out,
            verification=verification_out, support_score=support_score, evidence_count=len(self.ctx.pool),
            sources=list(sources.values()),
        )
