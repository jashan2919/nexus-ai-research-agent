"""Background-job bookkeeping that keeps documents and runs from getting stuck.

Three problems this module handles:

* **Enqueue failures.** If the broker is down when a job is queued, the document or run is marked
  failed with a clear message instead of staying ``pending`` or ``queued`` forever.
* **Duplicate deliveries.** Jobs claim their row with a conditional update (``pending`` → ``processing``,
  ``queued`` → ``running``), so a job delivered twice runs once.
* **Lost or abandoned jobs (Celery mode).** Redis can lose queued messages, and a killed worker leaves
  its row ``processing`` or ``running``. :func:`sweep_stale_jobs` runs periodically in the API process:
  it re-queues jobs that have waited too long and marks abandoned ones failed, so the user can retry.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import update

from app.database.base import utcnow
from app.database.session import session_scope
from app.models import Document, DocumentStatus, ResearchRun, RunStatus
from app.services.container import Container

logger = logging.getLogger(__name__)

QUEUE_UNAVAILABLE = "The job queue is unavailable, so this could not be started. Try again shortly."
DOCUMENT_INTERRUPTED = "Processing was interrupted because the worker stopped. Re-index the document to try again."
DOCUMENT_NEVER_STARTED = "No worker picked up this document. Re-index it to try again."
RUN_INTERRUPTED = "Interrupted because the worker stopped before the run finished. Ask the question again."
RUN_NEVER_STARTED = "No worker picked up this run. Ask the question again."


def queue_document(container: Container, document_id: str) -> bool:
    """Queue ingestion of a ``pending`` document. On failure, mark it failed and return False."""
    try:
        if container.dispatcher is None:
            raise RuntimeError("No task dispatcher configured")
        container.dispatcher.ingest_document(document_id)
        return True
    except Exception:
        logger.error("enqueue_failed", exc_info=True, extra={"document_id": document_id})
        with session_scope() as db:
            db.execute(update(Document)
                       .where(Document.id == document_id, Document.status == DocumentStatus.PENDING.value)
                       .values(status=DocumentStatus.FAILED.value, error_message=QUEUE_UNAVAILABLE))
        return False


def queue_run(container: Container, run_id: str) -> bool:
    """Queue a ``queued`` research run. On failure, mark it failed and return False."""
    try:
        if container.dispatcher is None:
            raise RuntimeError("No task dispatcher configured")
        container.dispatcher.run_research(run_id)
        return True
    except Exception:
        logger.error("enqueue_failed", exc_info=True, extra={"run_id": run_id})
        with session_scope() as db:
            db.execute(update(ResearchRun)
                       .where(ResearchRun.id == run_id, ResearchRun.status == RunStatus.QUEUED.value)
                       .values(status=RunStatus.FAILED.value, error_message=QUEUE_UNAVAILABLE,
                               finished_at=utcnow()))
        return False


def sweep_stale_jobs(container: Container) -> dict[str, int]:
    """Recover jobs lost by the broker or abandoned by a dead worker. Safe to run concurrently."""
    settings = container.settings
    now = utcnow()
    requeue_before = now - timedelta(minutes=settings.job_requeue_after_minutes)
    stale_before = now - timedelta(minutes=settings.job_stale_after_minutes)
    give_up_before = now - timedelta(hours=settings.job_give_up_after_hours)
    counts = {"runs_failed": 0, "runs_requeued": 0, "documents_failed": 0, "documents_requeued": 0}

    with session_scope() as db:
        # Abandoned mid-way: a worker claimed the job and then died. Not retried automatically, so a
        # document that crashes its worker cannot loop forever; the user can re-index or ask again.
        counts["runs_failed"] += db.execute(
            update(ResearchRun)
            .where(ResearchRun.status == RunStatus.RUNNING.value, ResearchRun.started_at < stale_before)
            .values(status=RunStatus.FAILED.value, error_message=RUN_INTERRUPTED, finished_at=now)
        ).rowcount  # type: ignore[attr-defined]
        counts["documents_failed"] += db.execute(
            update(Document)
            .where(Document.status == DocumentStatus.PROCESSING.value, Document.processing_started_at < stale_before)
            .values(status=DocumentStatus.FAILED.value, error_message=DOCUMENT_INTERRUPTED)
        ).rowcount  # type: ignore[attr-defined]
        # Never picked up for a whole day: give up rather than re-queue forever.
        counts["runs_failed"] += db.execute(
            update(ResearchRun)
            .where(ResearchRun.status == RunStatus.QUEUED.value, ResearchRun.created_at < give_up_before)
            .values(status=RunStatus.FAILED.value, error_message=RUN_NEVER_STARTED, finished_at=now)
        ).rowcount  # type: ignore[attr-defined]
        counts["documents_failed"] += db.execute(
            update(Document)
            .where(Document.status == DocumentStatus.PENDING.value, Document.created_at < give_up_before)
            .values(status=DocumentStatus.FAILED.value, error_message=DOCUMENT_NEVER_STARTED)
        ).rowcount  # type: ignore[attr-defined]
        # Waiting too long: the broker may have lost the message. Touching updated_at limits this to
        # one re-queue per window; the claim in each job makes a duplicate delivery harmless.
        run_ids = list(db.scalars(
            update(ResearchRun)
            .where(ResearchRun.status == RunStatus.QUEUED.value, ResearchRun.updated_at < requeue_before)
            .values(updated_at=now).returning(ResearchRun.id)))
        document_ids = list(db.scalars(
            update(Document)
            .where(Document.status == DocumentStatus.PENDING.value, Document.updated_at < requeue_before)
            .values(updated_at=now).returning(Document.id)))

    for run_id in run_ids:
        counts["runs_requeued"] += queue_run(container, run_id)
    for document_id in document_ids:
        counts["documents_requeued"] += queue_document(container, document_id)
    if any(counts.values()):
        logger.warning("stale_jobs_recovered", extra=counts)
    return counts
