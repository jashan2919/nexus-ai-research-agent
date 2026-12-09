"""Executes a queued ResearchRun end-to-end (called by the inline pool or a Celery worker)."""

from __future__ import annotations

import logging
import time
from typing import Any

from sqlalchemy import select, update

from app.agents.events import EventRecorder, to_jsonable
from app.agents.evidence import EvidencePool
from app.agents.extractive import ExtractiveReasoningEngine
from app.agents.reasoning import DocInfo, HistoryTurn, LLMReasoningEngine, ReasoningEngine
from app.agents.research_agent import AgentConfig, AgentError, ResearchAgent, RunCancelled
from app.core.logging import run_id_var
from app.database.base import utcnow
from app.database.session import session_factory
from app.llm.base import LLMError
from app.llm.factory import build_llm_client
from app.models import Document, DocumentStatus, Message, Report, ResearchRun, RunStatus
from app.services.container import Container
from app.services.reports import render_report_markdown
from app.tools.base import ToolContext, ToolExecutor
from app.tools.registry import build_registry

logger = logging.getLogger(__name__)


def load_scope(db: Any, owner_id: str, document_ids: list[str], collection_id: str | None) -> dict[str, DocInfo]:
    stmt = select(Document).where(Document.owner_id == owner_id, Document.status == DocumentStatus.INDEXED.value)
    if document_ids:
        stmt = stmt.where(Document.id.in_(document_ids))
    elif collection_id:
        stmt = stmt.where(Document.collection_id == collection_id)
    docs = db.scalars(stmt.order_by(Document.created_at)).all()
    return {d.id: DocInfo(d.id, d.filename, d.title, d.page_count) for d in docs}


def load_history(db: Any, conversation_id: str | None, before_run: str) -> list[HistoryTurn]:
    if not conversation_id:
        return []
    runs = db.scalars(
        select(ResearchRun).where(ResearchRun.conversation_id == conversation_id, ResearchRun.id != before_run,
                                  ResearchRun.status == RunStatus.COMPLETED.value)
        .order_by(ResearchRun.created_at.desc()).limit(3)
    ).all()
    return [HistoryTurn(r.question, r.answer_markdown or "") for r in reversed(runs)]


def build_engine(container: Container, provider: str, model: str) -> ReasoningEngine:
    client = build_llm_client(container.settings, provider, model)
    if client is None:
        return ExtractiveReasoningEngine(embedder=container.embedder)
    return LLMReasoningEngine(client, container.settings.injection_policy)


def execute_run(container: Container, run_id: str) -> str:
    token = run_id_var.set(run_id)
    try:
        return _execute(container, run_id)
    finally:
        run_id_var.reset(token)


def _execute(container: Container, run_id: str) -> str:
    settings = container.settings
    factory = session_factory()
    with factory() as db:
        # Claim the run atomically: a duplicate delivery of the same job (broker redelivery, or a
        # re-queue by the stale-job sweep) finds it no longer queued and does nothing.
        claimed = db.execute(update(ResearchRun)
                             .where(ResearchRun.id == run_id, ResearchRun.status == RunStatus.QUEUED.value)
                             .values(status=RunStatus.RUNNING.value, started_at=utcnow())).rowcount
        db.commit()
        run = db.get(ResearchRun, run_id)
        if run is None or not claimed:
            return run.status if run else "missing"
        owner_id, question, mode = run.owner_id, run.question, run.mode
        provider, model, options = run.provider, run.model, dict(run.options or {})
        documents = load_scope(db, owner_id, list(run.document_ids or []), run.collection_id)
        history = load_history(db, run.conversation_id, run_id)
        conversation_id, collection_id = run.conversation_id, run.collection_id
        restrict = bool(run.document_ids)

    recorder = EventRecorder(run_id, factory)
    started = time.perf_counter()
    engine: ReasoningEngine | None = None
    ctx: ToolContext | None = None
    status = RunStatus.FAILED.value
    try:
        engine = build_engine(container, provider, model)
        ctx = ToolContext(owner_id=owner_id, container=container, engine=engine, pool=EvidencePool(),
                          documents=documents, collection_id=None if restrict else collection_id,
                          restrict_to_documents=restrict, top_k=int(options.get("top_k", settings.retrieval_top_k)),
                          rerank=bool(options.get("rerank", True)), compress=bool(options.get("compress", True)))
        executor = ToolExecutor(build_registry(), recorder, max_retries=settings.agent_tool_retries)
        config = AgentConfig(mode=mode, max_subtasks=settings.agent_max_subtasks,
                             max_followups=settings.agent_max_followups,
                             verify_with_llm=settings.agent_verify_with_llm,
                             context_token_budget=settings.context_token_budget)
        _apply_search_mode_preference(executor, options.get("search_mode"))
        outcome = ResearchAgent(ctx, executor, recorder, config).run(question, history)
        latency = int((time.perf_counter() - started) * 1000)
        result = {
            "plan": outcome.plan.model_dump(), "key_points": to_jsonable(outcome.key_points),
            "limitations": outcome.limitations, "follow_up_questions": outcome.follow_up_questions,
            "assessments": outcome.assessments, "comparison": outcome.comparison, "summary": outcome.summary,
            "verification": outcome.verification, "sources": outcome.sources,
            "evidence_count": outcome.evidence_count, "engine": engine.name, "demo_mode": not engine.is_llm,
            "usage": engine.usage.as_dict(),
        }
        with factory() as db:
            run = db.get(ResearchRun, run_id)
            if run is None:
                return "missing"
            if run.status == RunStatus.CANCELLED.value:
                return run.status
            run.status = RunStatus.COMPLETED.value
            run.answer_markdown = outcome.answer_markdown
            run.result = result
            run.citations = outcome.citations
            run.confidence = outcome.confidence
            run.support_score = outcome.support_score
            _record_usage(run, engine, ctx, latency)
            if conversation_id:
                db.add(Message(conversation_id=conversation_id, role="assistant",
                               content=outcome.answer_markdown, run_id=run_id))
            if outcome.report is not None:
                markdown = render_report_markdown(outcome.report, outcome.citations, provider=provider, model=model,
                                                  confidence=outcome.confidence, question=question)
                db.add(Report(owner_id=owner_id, run_id=run_id, title=outcome.report.title[:300],
                              summary=outcome.report.executive_summary[:2000], content_markdown=markdown,
                              citations=outcome.citations,
                              meta={"mode": mode, "provider": provider, "model": model,
                                    "confidence": outcome.confidence, "support_score": outcome.support_score}))
            db.commit()
        status = RunStatus.COMPLETED.value
        logger.info("research_run_completed", extra={"ms": latency, "citations": len(outcome.citations),
                                                     "llm_calls": engine.usage.calls})
    except RunCancelled:
        status = RunStatus.CANCELLED.value
        recorder.info("final", "Run cancelled by user", status="failed")
        _finish(run_id, status, None, engine, ctx, started)
    except (AgentError, LLMError) as exc:
        message = exc.user_message
        recorder.info("final", f"Run failed: {message}", status="failed", detail={"error": message})
        _finish(run_id, RunStatus.FAILED.value, message, engine, ctx, started)
    except Exception:
        logger.exception("research_run_crashed")
        message = "Internal error during research. The failure has been logged."
        recorder.info("final", message, status="failed")
        _finish(run_id, RunStatus.FAILED.value, message, engine, ctx, started)
    return status


def _apply_search_mode_preference(executor: ToolExecutor, mode: str | None) -> None:
    """Honour a user's default search mode by mapping the hybrid tool onto the preferred one."""
    if mode in ("semantic", "keyword"):
        preferred = executor.registry.get(f"{mode}_search")
        if preferred is not None:
            executor.registry.override("document_search", preferred)


def _record_usage(run: ResearchRun, engine: ReasoningEngine | None, ctx: ToolContext | None, latency: int) -> None:
    if engine is not None:
        run.input_tokens = engine.usage.input_tokens
        run.output_tokens = engine.usage.output_tokens
        run.llm_calls = engine.usage.calls
    run.tool_calls = ctx.tool_calls if ctx else 0
    run.latency_ms = latency
    run.finished_at = utcnow()


def _finish(run_id: str, status: str, message: str | None, engine: ReasoningEngine | None,
            ctx: ToolContext | None, started: float) -> None:
    with session_factory()() as db:
        run = db.get(ResearchRun, run_id)
        if run is None:
            return
        if run.status != RunStatus.CANCELLED.value:
            run.status = status
        run.error_message = message
        _record_usage(run, engine, ctx, int((time.perf_counter() - started) * 1000))
        db.commit()
