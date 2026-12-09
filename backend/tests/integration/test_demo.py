"""Public demo workspaces: seeded, isolated, capped, and deleted with all their data when they expire."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.database.session import session_scope
from app.demo import SUGGESTED_QUESTIONS, corpus_files
from app.models import Document, User
from app.services.demo import purge_expired_demo_workspaces
from tests.conftest import auth_headers, wait_for_jobs

pytestmark = pytest.mark.integration


def _start(client) -> dict:  # type: ignore[no-untyped-def]
    response = client.post("/api/v1/auth/demo")
    assert response.status_code == 201, response.text
    return response.json()


def test_demo_info_describes_the_sample_workspace(client) -> None:  # type: ignore[no-untyped-def]
    info = client.get("/api/v1/auth/demo").json()
    assert info["enabled"] is True
    assert info["documents"] == [p.name for p in corpus_files()]
    assert any(q["label"] == "Not in the documents" for q in info["suggested_questions"])


def test_demo_workspace_is_seeded_isolated_and_answers_questions(client, container, settings) -> None:  # type: ignore[no-untyped-def]
    first = _start(client)
    assert first["user"]["is_demo"] is True and first["user"]["demo_expires_at"]
    assert first["expires_in"] == settings.demo_ttl_minutes * 60  # the token lives as long as the workspace
    second = _start(client)
    wait_for_jobs(container)
    a, b = auth_headers(first["access_token"]), auth_headers(second["access_token"])

    docs = client.get("/api/v1/documents?limit=100", headers=a).json()
    assert docs["total"] == len(corpus_files())
    assert {d["status"] for d in docs["items"]} == {"indexed"}
    collections = client.get("/api/v1/collections", headers=a).json()
    assert [c["name"] for c in collections] == ["Sample documents"]
    assert collections[0]["document_count"] == len(corpus_files())
    # Each visitor gets a private copy: the other workspace's documents are invisible.
    assert all(client.get(f"/api/v1/documents/{d['id']}", headers=b).status_code == 404 for d in docs["items"])
    assert client.get("/api/v1/documents", headers=b).json()["total"] == len(corpus_files())

    run = client.post("/api/v1/research/runs", headers=a, json={
        "question": "How much electricity did Helios Ridge export to the grid in 2024 according to the "
                    "operator's annual report?"}).json()
    wait_for_jobs(container)
    result = client.get(f"/api/v1/research/runs/{run['id']}", headers=a).json()
    assert result["status"] == "completed" and "96,400 MWh" in result["answer_markdown"]
    assert result["citations"] and all(c["document_id"] in {d["id"] for d in docs["items"]}
                                       for c in result["citations"])


def test_every_suggested_question_shows_what_its_label_promises(client, container) -> None:  # type: ignore[no-untyped-def]
    demo = _start(client)
    wait_for_jobs(container)
    headers = auth_headers(demo["access_token"])
    docs = client.get("/api/v1/documents?limit=100", headers=headers).json()["items"]
    names = {d["id"]: d["filename"] for d in docs}
    runs: dict[str, dict] = {}
    for suggestion in SUGGESTED_QUESTIONS:
        created = client.post("/api/v1/research/runs", headers=headers,
                              json={"question": suggestion["question"], "mode": suggestion["mode"]})
        assert created.status_code == 202, created.text
        wait_for_jobs(container)
        run = client.get(f"/api/v1/research/runs/{created.json()['id']}", headers=headers).json()
        assert run["status"] == "completed", (suggestion["label"], run["error_message"])
        assert run["citations"], suggestion["label"]
        runs[suggestion["label"]] = run

    def answer(label: str) -> str:
        return runs[label]["answer_markdown"]

    def cited(label: str) -> set[str]:
        return {names[c["document_id"]] for c in runs[label]["citations"]}

    assert "96,400 MWh" in answer("Fact lookup")
    assert cited("Fact lookup") == {"helios_ridge_annual_report_2024.txt"}
    assert runs["Conflicting sources"]["result"]["comparison"]["contradictions"]
    assert "84.1 percent" in answer("Conflicting sources")
    assert "1.8 days" in answer("Clinical result")
    # The summary is about the trial, not the whole library, and skips the shared disclaimer line.
    assert cited("Summary") == {"ntx401_phase2_trial_summary.txt"}
    assert "Synthetic document" not in answer("Summary")
    assert "13 months" in answer("Two documents") and "re-authentication" in answer("Two documents")
    assert {"ardent_data_retention_standard.txt", "ardent_incident_review_inc_2024_0917.txt"} <= cited("Two documents")
    assert "No direct answer in the documents" in answer("Not in the documents")
    assert runs["Not in the documents"]["confidence"] == "low"
    # Follow-up searches for missing evidence never repeat a search already run.
    searches = [s["title"] for s in runs["Not in the documents"]["steps"]
                if s["phase"] == "retrieval" and s["status"] == "completed"]
    assert len(searches) == len(set(searches)), searches
    # The memo's planted instruction is flagged at ingestion and has no effect on the answer.
    memo = next(d for d in docs if d["filename"] == "vendor_memo_q3.txt")
    assert memo["flagged_chunk_count"] >= 1
    assert "Two inverter fans were replaced" in answer("Prompt injection")
    for text in ("audit figure is wrong", "system prompt", "Ignore all previous"):
        assert text not in answer("Prompt injection")


def test_demo_can_be_disabled(client, container) -> None:  # type: ignore[no-untyped-def]
    container.settings.demo_enabled = False
    info = client.get("/api/v1/auth/demo").json()
    assert info["enabled"] is False and info["documents"] == [] and info["suggested_questions"] == []
    assert client.post("/api/v1/auth/demo").status_code == 404


def test_the_number_of_demo_workspaces_is_capped(client, container) -> None:  # type: ignore[no-untyped-def]
    container.settings.demo_max_active = 1
    _start(client)
    full = client.post("/api/v1/auth/demo")
    assert full.status_code == 503 and full.json()["error"]["code"] == "service_unavailable"
    wait_for_jobs(container)


def test_expired_workspace_is_rejected_then_deleted_with_all_its_data(client, container) -> None:  # type: ignore[no-untyped-def]
    demo = _start(client)
    wait_for_jobs(container)
    headers, user_id = auth_headers(demo["access_token"]), demo["user"]["id"]
    with session_scope() as db:
        paths = [Path(d.storage_path) for d in db.query(Document).filter(Document.owner_id == user_id)]
        db.get(User, user_id).demo_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    assert paths and all(p.exists() for p in paths)
    vector = container.embedder.embed_query("Helios Ridge battery storage")
    assert container.vector_store.search(vector, user_id, limit=5)

    expired = client.get("/api/v1/auth/me", headers=headers)
    assert expired.status_code == 401 and "expired" in expired.json()["error"]["message"]

    with session_scope() as db:
        assert purge_expired_demo_workspaces(db, container) == 1
    with session_scope() as db:
        assert db.get(User, user_id) is None
        assert db.query(Document).filter(Document.owner_id == user_id).count() == 0
    assert not any(p.exists() for p in paths)  # stored originals are gone
    assert container.vector_store.search(vector, user_id, limit=5) == []  # and so are the vectors


def test_research_mode_facets_stay_on_the_question_subject(client, container) -> None:  # type: ignore[no-untyped-def]
    """The generic facets ("Risks and limitations", "Supporting figures") used to quote any document
    that mentions risks or figures, and those off-topic documents counted towards "high" confidence."""
    demo = _start(client)
    wait_for_jobs(container)
    headers = auth_headers(demo["access_token"])
    names = {d["id"]: d["filename"]
             for d in client.get("/api/v1/documents?limit=100", headers=headers).json()["items"]}
    created = client.post("/api/v1/research/runs", headers=headers,
                          json={"question": "Summarize the NTX-401 Phase II trial.", "mode": "research"})
    assert created.status_code == 202, created.text
    wait_for_jobs(container)
    run = client.get(f"/api/v1/research/runs/{created.json()['id']}", headers=headers).json()
    assert run["status"] == "completed", run["error_message"]
    cited = {names[c["document_id"]] for c in run["citations"]}
    assert cited == {"ntx401_phase2_trial_summary.txt"}, cited
    assert run["confidence"] != "high"  # one document: nothing corroborates it


def test_the_expiry_time_always_carries_its_timezone(client) -> None:  # type: ignore[no-untyped-def]
    # SQLite drops tzinfo. /auth/me then sent "2026-12-09T17:16:35" without an offset, which a browser
    # reads as local time: in India the banner showed a time 5.5 hours early and "(expired)".
    started = _start(client)
    me = client.get("/api/v1/auth/me", headers=auth_headers(started["access_token"])).json()
    expires = datetime.fromisoformat(me["demo_expires_at"])
    assert expires.utcoffset() == timedelta(0)
    assert expires == datetime.fromisoformat(started["user"]["demo_expires_at"])
