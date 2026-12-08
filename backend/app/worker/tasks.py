"""Celery tasks. Each worker process lazily builds one service container."""

from __future__ import annotations

import threading

from app.core.config import get_settings
from app.database.session import init_db
from app.services.container import Container, build_container
from app.worker.celery_app import celery_app

_container: Container | None = None
_lock = threading.Lock()


def worker_container() -> Container:
    global _container
    with _lock:
        if _container is None:
            settings = get_settings()
            init_db(settings)
            # Workers execute jobs; they never dispatch new ones.
            _container = build_container(settings, with_dispatcher=False)
    return _container


@celery_app.task(name="nexus.ingest_document", acks_late=True)
def ingest_document_task(document_id: str) -> str:
    from app.services.ingestion import process_document

    return process_document(worker_container(), document_id)


@celery_app.task(name="nexus.run_research", acks_late=True)
def run_research_task(run_id: str) -> str:
    from app.agents.runner import execute_run

    return execute_run(worker_container(), run_id)
