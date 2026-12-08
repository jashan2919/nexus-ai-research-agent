"""Background job dispatch.

``InlineDispatcher`` runs jobs on a bounded thread pool inside the API process
(zero-infrastructure local mode). ``CeleryDispatcher`` enqueues them on Redis for
separate worker processes (production). Job bodies are identical in both cases.
"""

from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.services.container import Container

logger = logging.getLogger(__name__)


class TaskDispatcher(Protocol):
    def ingest_document(self, document_id: str) -> None: ...

    def run_research(self, run_id: str) -> None: ...

    def shutdown(self) -> None: ...


class InlineDispatcher:
    def __init__(self, container: Container, max_workers: int) -> None:
        self._container = container
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="nexus-job")
        self.futures: list[Future[object]] = []

    def _submit(self, fn, *args) -> None:  # type: ignore[no-untyped-def]
        future = self._pool.submit(fn, *args)
        future.add_done_callback(_log_failure)
        self.futures = [f for f in self.futures if not f.done()] + [future]

    def ingest_document(self, document_id: str) -> None:
        from app.services.ingestion import process_document

        self._submit(process_document, self._container, document_id)

    def run_research(self, run_id: str) -> None:
        from app.agents.runner import execute_run

        self._submit(execute_run, self._container, run_id)

    def wait_all(self, timeout: float = 60.0) -> None:
        """Block until queued jobs finish (used by tests and the evaluation harness)."""
        for future in list(self.futures):
            future.result(timeout=timeout)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


class CeleryDispatcher:
    def ingest_document(self, document_id: str) -> None:
        from app.worker.tasks import ingest_document_task

        ingest_document_task.delay(document_id)

    def run_research(self, run_id: str) -> None:
        from app.worker.tasks import run_research_task

        run_research_task.delay(run_id)

    def shutdown(self) -> None:
        return None


def _log_failure(future: Future[object]) -> None:
    exc = future.exception() if not future.cancelled() else None
    if exc is not None:
        logger.error("background_job_crashed", exc_info=exc)


def build_dispatcher(container: Container) -> TaskDispatcher:
    if container.settings.task_backend == "celery":
        return CeleryDispatcher()
    return InlineDispatcher(container, container.settings.inline_workers)
