from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    MAX_QUERY_INT,
    container_dep,
    get_current_user,
    get_current_user_id,
    get_owned,
    rate_limit,
)
from app.api.routes.search import validate_document_ids
from app.core.errors import BadRequestError, ConflictError
from app.database.session import get_db, session_factory
from app.llm.factory import resolve_model
from app.models import (
    TERMINAL_RUN_STATUSES,
    AgentStep,
    Collection,
    Conversation,
    Document,
    DocumentStatus,
    Message,
    Report,
    ResearchRun,
    RunStatus,
    User,
)
from app.rag.text import truncate
from app.schemas.api import AgentStepOut, ResearchRequest, ResearchRunOut, ResearchRunSummary
from app.services.container import Container
from app.services.jobs import queue_run
from app.services.preferences import get_prefs

router = APIRouter(prefix="/research", tags=["research"])

SSE_POLL_SECONDS = 0.35
SSE_HEARTBEAT_SECONDS = 15.0
SSE_MAX_SECONDS = 30 * 60


def run_out(db: Session, run: ResearchRun, include_steps: bool = True) -> ResearchRunOut:
    out = ResearchRunOut.model_validate(run)
    if include_steps:
        steps = db.scalars(select(AgentStep).where(AgentStep.run_id == run.id).order_by(AgentStep.seq)).all()
        out.steps = [AgentStepOut.model_validate(s) for s in steps]
    out.report_id = db.scalar(select(Report.id).where(Report.run_id == run.id).order_by(Report.created_at.desc()))
    return out


@router.post("/runs", response_model=ResearchRunOut, status_code=status.HTTP_202_ACCEPTED,
             summary="Start an autonomous research run",
             dependencies=[Depends(rate_limit("research", "rate_limit_research_per_minute"))])
def create_run(body: ResearchRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db),
               container: Container = Depends(container_dep)) -> ResearchRunOut:
    settings = container.settings
    # Ownership first, so a foreign id is always a 404 whatever the caller's own library holds.
    if body.collection_id:
        get_owned(db, Collection, body.collection_id, user.id, "Collection")
    existing = get_owned(db, Conversation, body.conversation_id, user.id, "Conversation") \
        if body.conversation_id else None
    doc_ids = validate_document_ids(db, user.id, body.document_ids)
    if body.mode == "compare" and len(doc_ids) == 1:
        raise BadRequestError("Select at least two documents to compare (or none to let the agent choose)")
    scope = [Document.owner_id == user.id, Document.status == DocumentStatus.INDEXED.value]
    if doc_ids:
        scope.append(Document.id.in_(doc_ids))
    elif body.collection_id:
        scope.append(Document.collection_id == body.collection_id)
    if not db.scalar(select(func.count(Document.id)).where(*scope)):
        raise BadRequestError("No indexed documents in the selected scope. Upload documents and wait for "
                              "indexing to complete.")

    prefs = get_prefs(db, user)
    provider, model = resolve_model(settings, body.provider or prefs.llm_provider, body.model or prefs.llm_model)
    if existing is not None:
        conversation = existing
    else:
        conversation = Conversation(owner_id=user.id, title=truncate(body.question, 120),
                                    collection_id=body.collection_id)
        db.add(conversation)
        db.flush()
    run = ResearchRun(
        owner_id=user.id, conversation_id=conversation.id, question=body.question, mode=body.mode,
        status=RunStatus.QUEUED.value, collection_id=body.collection_id, document_ids=doc_ids,
        provider=provider, model=model,
        options={"top_k": body.top_k or prefs.top_k,
                 "rerank": prefs.rerank_enabled if body.rerank is None else body.rerank,
                 "compress": prefs.compression_enabled if body.compress is None else body.compress,
                 "search_mode": prefs.search_mode},
    )
    db.add(run)
    db.flush()
    db.add(Message(conversation_id=conversation.id, role="user", content=body.question, run_id=run.id))
    conversation.updated_at = run.created_at
    db.commit()
    if not queue_run(container, run.id):
        db.refresh(run)  # marked failed: the job queue was unavailable
    return run_out(db, run)


@router.get("/runs", response_model=list[ResearchRunSummary], summary="List research runs")
def list_runs(limit: Annotated[int, Query(ge=1, le=200)] = 50,
              offset: Annotated[int, Query(ge=0, le=MAX_QUERY_INT)] = 0,
              status_filter: Annotated[str | None, Query(alias="status")] = None,
              user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[ResearchRun]:
    stmt = select(ResearchRun).where(ResearchRun.owner_id == user.id)
    if status_filter:
        stmt = stmt.where(ResearchRun.status == status_filter)
    stmt = stmt.order_by(ResearchRun.created_at.desc(), ResearchRun.id.desc())
    return list(db.scalars(stmt.limit(limit).offset(offset)).all())


@router.get("/runs/{run_id}", response_model=ResearchRunOut, summary="Run details, result, citations and timeline")
def get_run(run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> ResearchRunOut:
    return run_out(db, get_owned(db, ResearchRun, run_id, user.id, "Research run"))


@router.post("/runs/{run_id}/cancel", response_model=ResearchRunOut, summary="Cancel a queued or running run")
def cancel_run(run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> ResearchRunOut:
    run = get_owned(db, ResearchRun, run_id, user.id, "Research run")
    if run.status in TERMINAL_RUN_STATUSES:
        raise ConflictError(f"Run already {run.status}")
    run.status = RunStatus.CANCELLED.value
    run.error_message = "Cancelled by user"
    db.commit()
    return run_out(db, run)


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run(run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    run = get_owned(db, ResearchRun, run_id, user.id, "Research run")
    if run.status not in TERMINAL_RUN_STATUSES:
        raise ConflictError("Cancel the run before deleting it")
    db.delete(run)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _check_run_owner(run_id: str, user_id: str) -> None:
    with session_factory()() as db:
        get_owned(db, ResearchRun, run_id, user_id, "Research run")


def _fetch_events(run_id: str, after: int) -> tuple[list[dict], str | None]:
    with session_factory()() as db:
        steps = db.scalars(select(AgentStep).where(AgentStep.run_id == run_id, AgentStep.seq > after)
                           .order_by(AgentStep.seq).limit(200)).all()
        status_value = db.scalar(select(ResearchRun.status).where(ResearchRun.id == run_id))
        return [AgentStepOut.model_validate(s).model_dump(mode="json") for s in steps], status_value


def _event_id(value: str | None) -> int:
    """Parse a Last-Event-ID header. Anything but a plain in-range number means "from the start"."""
    if not value or not value.isascii() or not value.isdigit():  # isdigit() alone accepts "²"
        return 0
    number = int(value)
    return number if number <= MAX_QUERY_INT else 0


@router.get("/runs/{run_id}/events", summary="Server-Sent Events stream of agent execution steps",
            response_class=StreamingResponse,
            responses={200: {"content": {"text/event-stream": {}},
                             "description": "`event: step` per agent step; `event: done` when the run ends"}})
async def stream_events(
    run_id: str,
    request: Request,
    after: Annotated[int, Query(ge=0, le=MAX_QUERY_INT, description="Only send steps with seq greater than this")] = 0,
    last_event_id: Annotated[str | None, Header()] = None,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    # No request-scoped session here: it would hold a pooled connection for the whole stream.
    await run_in_threadpool(_check_run_owner, run_id, user_id)
    start_after = max(after, _event_id(last_event_id))

    async def generator() -> AsyncIterator[str]:
        last = start_after
        started = last_beat = time.monotonic()
        yield "retry: 2000\n\n"
        while time.monotonic() - started < SSE_MAX_SECONDS:
            if await request.is_disconnected():
                return
            steps, run_status = await run_in_threadpool(_fetch_events, run_id, last)
            for step in steps:
                last = step["seq"]
                yield f"id: {last}\nevent: step\ndata: {json.dumps(step)}\n\n"
            if run_status is None:
                yield 'event: error\ndata: {"message": "run deleted"}\n\n'
                return
            if not steps and run_status in TERMINAL_RUN_STATUSES:
                yield f"event: done\ndata: {json.dumps({'status': run_status})}\n\n"
                return
            if time.monotonic() - last_beat > SSE_HEARTBEAT_SECONDS:
                last_beat = time.monotonic()
                yield ": keep-alive\n\n"
            if not steps:
                await asyncio.sleep(SSE_POLL_SECONDS)
        yield 'event: timeout\ndata: {"message": "stream time limit reached; reconnect to continue"}\n\n'

    return StreamingResponse(generator(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no",
                                      "Connection": "keep-alive"})
