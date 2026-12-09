"""Jobs never get stuck: enqueue failures, duplicate deliveries and abandoned jobs all end in a clear state."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import update

from app.agents.runner import execute_run
from app.database.base import utcnow
from app.database.session import session_scope
from app.models import Document, ResearchRun
from app.services import jobs
from app.services.ingestion import process_document
from tests.conftest import ENERGY_DOC, upload, wait_for_jobs

pytestmark = pytest.mark.integration

QUESTION = {"question": "How much electricity did the plant export?"}


def _broken_queue(*_args) -> None:  # type: ignore[no-untyped-def]
    raise ConnectionError("broker unreachable")


def _indexed_document(client, user, container) -> dict:  # type: ignore[no-untyped-def]
    doc = upload(client, user["headers"], "energy.txt", ENERGY_DOC.encode())
    wait_for_jobs(container)
    return doc


def test_upload_with_broker_down_marks_the_document_failed(client, user, container, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(container.dispatcher, "ingest_document", _broken_queue)
    doc = upload(client, user["headers"], "energy.txt", ENERGY_DOC.encode())
    assert doc["status"] == "failed" and doc["error_message"] == jobs.QUEUE_UNAVAILABLE

    monkeypatch.undo()  # the broker is back: re-indexing the failed document works
    response = client.post(f"/api/v1/documents/{doc['id']}/reindex", headers=user["headers"])
    assert response.status_code == 202, response.text
    wait_for_jobs(container)
    assert client.get(f"/api/v1/documents/{doc['id']}", headers=user["headers"]).json()["status"] == "indexed"


def test_research_with_broker_down_marks_the_run_failed(client, user, container, monkeypatch):  # type: ignore[no-untyped-def]
    _indexed_document(client, user, container)
    monkeypatch.setattr(container.dispatcher, "run_research", _broken_queue)
    response = client.post("/api/v1/research/runs", json=QUESTION, headers=user["headers"])
    assert response.status_code == 202, response.text
    run = response.json()
    assert run["status"] == "failed" and run["error_message"] == jobs.QUEUE_UNAVAILABLE


def test_duplicate_deliveries_do_nothing(client, user, container):  # type: ignore[no-untyped-def]
    doc = _indexed_document(client, user, container)
    run = client.post("/api/v1/research/runs", json=QUESTION, headers=user["headers"]).json()
    wait_for_jobs(container)
    before = client.get(f"/api/v1/research/runs/{run['id']}", headers=user["headers"]).json()
    doc_before = client.get(f"/api/v1/documents/{doc['id']}", headers=user["headers"]).json()
    assert before["status"] == "completed" and doc_before["status"] == "indexed"

    assert process_document(container, doc["id"]) == "indexed"  # not re-processed
    assert execute_run(container, run["id"]) == "completed"  # not re-run
    assert client.get(f"/api/v1/research/runs/{run['id']}", headers=user["headers"]).json() == before
    assert client.get(f"/api/v1/documents/{doc['id']}", headers=user["headers"]).json() == doc_before


def test_sweep_recovers_lost_and_abandoned_jobs(client, user, container, monkeypatch):  # type: ignore[no-untyped-def]
    _indexed_document(client, user, container)
    queued: list[str] = []
    monkeypatch.setattr(container.dispatcher, "ingest_document", queued.append)
    monkeypatch.setattr(container.dispatcher, "run_research", queued.append)

    lost_doc = upload(client, user["headers"], "lost.txt", b"Lost: " + ENERGY_DOC.encode())  # broker lost it
    stuck_doc = upload(client, user["headers"], "stuck.txt", b"Stuck: " + ENERGY_DOC.encode())  # worker died
    lost_run = client.post("/api/v1/research/runs", json=QUESTION, headers=user["headers"]).json()
    stuck_run = client.post("/api/v1/research/runs", json=QUESTION, headers=user["headers"]).json()
    old_run = client.post("/api/v1/research/runs", json=QUESTION, headers=user["headers"]).json()
    fresh_run = client.post("/api/v1/research/runs", json=QUESTION, headers=user["headers"]).json()
    queued.clear()

    hours_ago = utcnow() - timedelta(hours=2)
    with session_scope() as db:
        db.execute(update(Document).where(Document.id == lost_doc["id"]).values(updated_at=hours_ago))
        db.execute(update(Document).where(Document.id == stuck_doc["id"])
                   .values(status="processing", processing_started_at=hours_ago))
        db.execute(update(ResearchRun).where(ResearchRun.id == lost_run["id"]).values(updated_at=hours_ago))
        db.execute(update(ResearchRun).where(ResearchRun.id == stuck_run["id"])
                   .values(status="running", started_at=hours_ago))
        db.execute(update(ResearchRun).where(ResearchRun.id == old_run["id"])
                   .values(created_at=utcnow() - timedelta(days=2), updated_at=hours_ago))

    counts = jobs.sweep_stale_jobs(container)
    assert counts == {"runs_failed": 2, "runs_requeued": 1, "documents_failed": 1, "documents_requeued": 1}
    assert sorted(queued) == sorted([lost_doc["id"], lost_run["id"]])

    def status(kind: str, item: dict) -> tuple[str, str | None]:
        body = client.get(f"/api/v1/{kind}/{item['id']}", headers=user["headers"]).json()
        return body["status"], body["error_message"]

    assert status("documents", stuck_doc) == ("failed", jobs.DOCUMENT_INTERRUPTED)
    assert status("documents", lost_doc) == ("pending", None)
    assert status("research/runs", stuck_run) == ("failed", jobs.RUN_INTERRUPTED)
    assert status("research/runs", old_run) == ("failed", jobs.RUN_NEVER_STARTED)
    assert status("research/runs", lost_run) == ("queued", None)
    assert status("research/runs", fresh_run) == ("queued", None)  # waited only briefly: left alone

    queued.clear()  # a second sweep right away re-queues nothing: one re-queue per window
    assert jobs.sweep_stale_jobs(container) == dict.fromkeys(counts, 0) and not queued
