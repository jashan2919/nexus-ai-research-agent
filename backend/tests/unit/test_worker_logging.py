"""The Celery worker must log through the application's handler, not through Celery's stdout proxy."""

from __future__ import annotations

import logging
import sys

import pytest


def test_worker_logs_reach_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    from celery.utils.log import LoggingProxy

    from app.worker.celery_app import celery_app

    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    saved_out, saved_err = sys.stdout, sys.stderr
    try:
        # What `celery worker` does at start-up (redirect_stdouts defaults to on).
        celery_app.log.setup(loglevel="INFO", redirect_stdouts=True)
        assert not isinstance(sys.stdout, LoggingProxy), "stdout was redirected into the logger"
        logging.getLogger("celery.app.trace").info(
            "Task %(name)s[%(id)s] succeeded in %(runtime)ss: %(return_value)s",
            {"name": "nexus.ingest_document", "id": "abc", "runtime": 1.0, "return_value": "indexed"})
    finally:
        sys.stdout, sys.stderr = saved_out, saved_err
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)
    assert "Task nexus.ingest_document[abc] succeeded" in capsys.readouterr().out
