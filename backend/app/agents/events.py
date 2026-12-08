"""Agent execution event log.

Each event is committed immediately to ``agent_steps`` in its own short transaction,
so the SSE endpoint (in any API process) can stream progress in real time and the
full timeline can be replayed later.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AgentStep, ResearchRun, RunStatus

logger = logging.getLogger(__name__)


def to_jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [to_jsonable(v) for v in value]
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(value)


class StepHandle:
    def __init__(self, recorder: EventRecorder, key: str, phase: str, title: str, tool: str | None) -> None:
        self._recorder = recorder
        self.key = key
        self.phase = phase
        self.title = title
        self.tool = tool
        self.detail: dict[str, Any] = {}
        self._start = time.perf_counter()
        self.done = False

    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._start) * 1000)

    def complete(self, *, title: str | None = None, detail: dict[str, Any] | None = None) -> None:
        if self.done:
            return
        self.done = True
        if detail:
            self.detail.update(detail)
        self._recorder.emit(step_key=self.key, phase=self.phase, status="completed", title=title or self.title,
                            tool=self.tool, detail=self.detail, duration_ms=self.elapsed_ms())

    def fail(self, error: str, *, detail: dict[str, Any] | None = None) -> None:
        if self.done:
            return
        self.done = True
        if detail:
            self.detail.update(detail)
        self.detail["error"] = error
        self._recorder.emit(step_key=self.key, phase=self.phase, status="failed", title=self.title,
                            tool=self.tool, detail=self.detail, duration_ms=self.elapsed_ms())


class EventRecorder:
    def __init__(self, run_id: str, session_factory: Callable[[], Session]) -> None:
        self.run_id = run_id
        self._session_factory = session_factory
        self._lock = threading.Lock()
        with self._session_factory() as db:
            self._seq = db.scalar(select(func.coalesce(func.max(AgentStep.seq), 0)).where(AgentStep.run_id == run_id))
        self._counter = 0

    def _next_key(self, phase: str) -> str:
        self._counter += 1
        return f"{phase}-{self._counter}"

    def emit(self, *, step_key: str, phase: str, status: str, title: str, tool: str | None = None,
             detail: dict[str, Any] | None = None, duration_ms: int | None = None) -> None:
        with self._lock:
            self._seq += 1
            seq = self._seq
        try:
            with self._session_factory() as db:
                db.add(AgentStep(run_id=self.run_id, seq=seq, step_key=step_key, phase=phase, status=status,
                                 title=title[:300], tool=tool, detail=to_jsonable(detail or {}),
                                 duration_ms=duration_ms))
                db.commit()
        except Exception:
            logger.exception("agent_event_persist_failed", extra={"phase": phase})

    def start(self, phase: str, title: str, *, tool: str | None = None,
              detail: dict[str, Any] | None = None) -> StepHandle:
        handle = StepHandle(self, self._next_key(phase), phase, title, tool)
        if detail:
            handle.detail.update(detail)
        self.emit(step_key=handle.key, phase=phase, status="started", title=title, tool=tool, detail=handle.detail)
        return handle

    @contextmanager
    def step(self, phase: str, title: str, *, tool: str | None = None,
             detail: dict[str, Any] | None = None) -> Iterator[StepHandle]:
        handle = self.start(phase, title, tool=tool, detail=detail)
        try:
            yield handle
        except Exception as exc:
            handle.fail(getattr(exc, "user_message", None) or str(exc) or type(exc).__name__)
            raise
        else:
            handle.complete()

    def info(self, phase: str, title: str, *, tool: str | None = None, status: str = "info",
             detail: dict[str, Any] | None = None) -> None:
        self.emit(step_key=self._next_key(phase), phase=phase, status=status, title=title, tool=tool,
                  detail=detail)

    def is_cancelled(self) -> bool:
        with self._session_factory() as db:
            status = db.scalar(select(ResearchRun.status).where(ResearchRun.id == self.run_id))
        return status == RunStatus.CANCELLED.value
