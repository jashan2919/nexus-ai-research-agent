"""Celery application (production background processing over Redis).

Start a worker with:  celery -A app.worker.celery_app worker --loglevel=INFO
"""

from __future__ import annotations

from celery import Celery
from celery.signals import worker_process_init

from app.core.config import get_settings
from app.core.logging import configure_logging

settings = get_settings()

celery_app = Celery("nexus", broker=settings.redis_url, backend=settings.redis_url, include=["app.worker.tasks"])
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_acks_late=True,  # a job is re-delivered if a worker dies mid-task
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # long-running jobs: do not hoard tasks
    task_time_limit=900,
    task_soft_time_limit=840,
    result_expires=3600,
    broker_connection_retry_on_startup=True,
    task_routes={"nexus.ingest_document": {"queue": "ingestion"}, "nexus.run_research": {"queue": "research"}},
)


@worker_process_init.connect
def _init_worker(**_: object) -> None:
    configure_logging(settings.log_level, settings.log_json)
