"""End-to-end: upload → index → search → agent run (demo engine) → citations → SSE → reports."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.database.session import session_factory
from app.models import Chunk
from tests.conftest import ENERGY_DOC, POLICY_DOC, auth_headers, register, upload, wait_for_jobs

pytestmark = pytest.mark.integration


@pytest.fixture
def corpus(client, user, container):  # type: ignore[no-untyped-def]
    a = upload(client, user["headers"], "helios_annual_report.txt", ENERGY_DOC.encode())
    b = upload(client, user["headers"], "state_policy_review.txt", POLICY_DOC.encode())
    wait_for_jobs(container)
    return {"report": a["id"], "policy": b["id"]}


def _run(client, headers, container, **body) -> dict:  # type: ignore[no-untyped-def]
    response = client.post("/api/v1/research/runs", headers=headers, json=body)
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    wait_for_jobs(container)
    detail = client.get(f"/api/v1/research/runs/{run_id}", headers=headers)
    assert detail.status_code == 200
    return detail.json()


def _assert_citations_are_real(run: dict, user_id: str) -> None:
    assert run["citations"], "expected at least one citation"
    with session_factory()() as db:
        for c in run["citations"]:
            chunk = db.scalar(select(Chunk).where(Chunk.id == c["chunk_id"]))
            assert chunk is not None, "citation must reference a stored chunk"
            assert chunk.owner_id == user_id
            assert chunk.document_id == c["document_id"]
            assert (chunk.page_start, chunk.page_end) == (c["page_start"], c["page_end"])
            assert (chunk.char_start, chunk.char_end) == (c["char_start"], c["char_end"])
            for fragment in c["quote"].split("…"):
                fragment = " ".join(fragment.split())
                if fragment:
                    assert fragment in " ".join(chunk.text.split()), "quoted evidence must be verbatim"
    refs = [c["ref"] for c in run["citations"]]
    assert refs == list(range(1, len(refs) + 1)), "citations are numbered in order of appearance"
    import re

    used = {int(n) for n in re.findall(r"\[(\d+)\]", run["answer_markdown"])}
    assert used <= set(refs), "every marker in the answer resolves to a citation"


def test_search_modes_return_ranked_results(client, user, corpus):  # type: ignore[no-untyped-def]
    for mode in ("semantic", "keyword", "hybrid"):
        response = client.post("/api/v1/search", headers=user["headers"],
                               json={"query": "interconnection queue delays", "mode": mode, "top_k": 3})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["results"], mode
        assert "interconnection" in body["results"][0]["text"].lower()
        scores = [r["score"] for r in body["results"]]
        assert scores == sorted(scores, reverse=True)
    hybrid = client.post("/api/v1/search", headers=user["headers"],
                         json={"query": "LFP cycle life", "mode": "hybrid", "top_k": 5}).json()
    assert hybrid["reranker"] == "heuristic"
    assert set(hybrid["candidate_counts"]) >= {"semantic", "keyword", "fused"}


def test_answer_run_produces_grounded_cited_answer(client, user, container, corpus):  # type: ignore[no-untyped-def]
    run = _run(client, user["headers"], container,
               question="How much battery storage did Helios Grid deploy in 2025?", mode="answer")
    assert run["status"] == "completed", run["error_message"]
    assert "1,240 MWh" in run["answer_markdown"]
    assert run["result"]["demo_mode"] is True
    assert "Demo mode" in run["answer_markdown"]
    _assert_citations_are_real(run, user["id"])
    phases = [s["phase"] for s in run["steps"]]
    for phase in ("planning", "decomposition", "tool_selection", "retrieval", "analysis", "generation",
                  "verification", "final"):
        assert phase in phases, phase
    seqs = [s["seq"] for s in run["steps"]]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    completed = [s for s in run["steps"] if s["status"] == "completed" and s["phase"] == "retrieval"]
    assert completed and all(s["duration_ms"] is not None for s in completed)
    verification = run["result"]["verification"]
    assert verification["support_score"] is not None and verification["support_score"] > 0.5
    assert run["tool_calls"] >= 2 and run["latency_ms"] is not None


def test_compare_run_detects_contradictions(client, user, container, corpus):  # type: ignore[no-untyped-def]
    run = _run(client, user["headers"], container,
               question="Compare the documents on battery storage deployment and interconnection delays",
               mode="compare", document_ids=[corpus["report"], corpus["policy"]])
    assert run["status"] == "completed", run["error_message"]
    comparison = run["result"]["comparison"]
    assert comparison is not None and len(comparison["aspects"]) >= 1
    assert comparison["contradictions"], "1,240 vs 1,100 MWh should be flagged"
    assert any(s["tool"] == "document_comparison" for s in run["steps"])
    _assert_citations_are_real(run, user["id"])
    cited_docs = {c["document_id"] for c in run["citations"]}
    assert cited_docs == {corpus["report"], corpus["policy"]}


def test_research_mode_creates_exportable_report(client, user, container, corpus):  # type: ignore[no-untyped-def]
    run = _run(client, user["headers"], container,
               question="What are the main risks for Helios Grid and how could they be mitigated?", mode="research")
    assert run["status"] == "completed", run["error_message"]
    assert run["report_id"], "research mode auto-generates a report"
    report = client.get(f"/api/v1/reports/{run['report_id']}", headers=user["headers"]).json()
    assert report["content_markdown"].startswith("# ")
    assert "## Sources" in report["content_markdown"]
    md = client.get(f"/api/v1/reports/{run['report_id']}/export?format=md", headers=user["headers"])
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "attachment" in md.headers["content-disposition"]
    pdf = client.get(f"/api/v1/reports/{run['report_id']}/export?format=pdf", headers=user["headers"])
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    phases = {s["phase"] for s in run["steps"]}
    assert "report" in phases


def test_summarize_and_manual_report(client, user, container, corpus):  # type: ignore[no-untyped-def]
    run = _run(client, user["headers"], container, question="Summarize the Helios Grid annual report",
               mode="summarize", document_ids=[corpus["report"]])
    assert run["status"] == "completed", run["error_message"]
    assert run["result"]["summary"]["executive_summary"]
    created = client.post("/api/v1/reports", headers=user["headers"], json={"run_id": run["id"]})
    assert created.status_code == 201, created.text
    listed = client.get("/api/v1/reports", headers=user["headers"]).json()
    assert any(r["id"] == created.json()["id"] for r in listed)


def test_sse_stream_replays_all_steps_and_finishes(client, user, container, corpus):  # type: ignore[no-untyped-def]
    run = _run(client, user["headers"], container, question="What cell chemistry does Helios Grid use?")
    events: list[tuple[str, dict]] = []
    with client.stream("GET", f"/api/v1/research/runs/{run['id']}/events", headers=user["headers"]) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        event = None
        for line in response.iter_lines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and event:
                events.append((event, json.loads(line.split(":", 1)[1])))
                if event == "done":
                    break
    assert events[-1] == ("done", {"status": "completed"})
    assert len([e for e in events if e[0] == "step"]) == len(run["steps"])
    resumed = []
    last = run["steps"][-3]["seq"]
    with client.stream("GET", f"/api/v1/research/runs/{run['id']}/events",
                       headers={**user["headers"], "Last-Event-ID": str(last)}) as response:
        for line in response.iter_lines():
            if line.startswith("id:"):
                resumed.append(int(line.split(":", 1)[1]))
    assert resumed == [s["seq"] for s in run["steps"] if s["seq"] > last]


def test_follow_up_in_same_conversation(client, user, container, corpus):  # type: ignore[no-untyped-def]
    first = _run(client, user["headers"], container, question="What risks does Helios Grid face?")
    second = _run(client, user["headers"], container, question="How long were the delays?",
                  conversation_id=first["conversation_id"])
    assert second["status"] == "completed"
    conv = client.get(f"/api/v1/conversations/{first['conversation_id']}", headers=user["headers"]).json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant", "user", "assistant"]
    assert conv["run_count"] == 2


def test_run_without_documents_is_rejected(client, user):  # type: ignore[no-untyped-def]
    response = client.post("/api/v1/research/runs", headers=user["headers"], json={"question": "Anything?"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"


def test_compare_requires_two_documents(client, user, corpus):  # type: ignore[no-untyped-def]
    response = client.post("/api/v1/research/runs", headers=user["headers"],
                           json={"question": "Compare it", "mode": "compare", "document_ids": [corpus["report"]]})
    assert response.status_code == 400


def test_cancel_and_delete_run(client, user, container, corpus):  # type: ignore[no-untyped-def]
    run = _run(client, user["headers"], container, question="What cell chemistry does Helios Grid use?")
    again = client.post(f"/api/v1/research/runs/{run['id']}/cancel", headers=user["headers"])
    assert again.status_code == 409  # already completed
    assert client.delete(f"/api/v1/research/runs/{run['id']}", headers=user["headers"]).status_code == 204
    assert client.get(f"/api/v1/research/runs/{run['id']}", headers=user["headers"]).status_code == 404


def test_dashboard_reflects_activity(client, user, container, corpus):  # type: ignore[no-untyped-def]
    _run(client, user["headers"], container, question="What cell chemistry does Helios Grid use?")
    stats = client.get("/api/v1/dashboard", headers=user["headers"]).json()
    assert stats["documents_total"] == 2 and stats["documents_indexed"] == 2
    assert stats["research_runs"] == 1 and stats["runs_completed"] == 1 and stats["research_sessions"] == 1
    assert stats["chunks"] > 0
    assert {a["type"] for a in stats["recent_activity"]} >= {"document", "research"}


def test_sse_stream_holds_no_pooled_connection(client, user, container, corpus, monkeypatch):  # type: ignore[no-untyped-def]
    """A stream can stay open for SSE_MAX_SECONDS. It must not keep a request-scoped session open,
    or each open stream would hold one of the pool's connections the whole time."""
    from app.api.routes import research as research_routes
    from app.database.session import get_engine

    run = _run(client, user["headers"], container, question="What cell chemistry does Helios Grid use?")
    seen: list[int] = []
    original = research_routes._fetch_events

    def spy(run_id: str, after: int):  # type: ignore[no-untyped-def]
        seen.append(get_engine().pool.checkedout())
        return original(run_id, after)

    monkeypatch.setattr(research_routes, "_fetch_events", spy)
    with client.stream("GET", f"/api/v1/research/runs/{run['id']}/events", headers=user["headers"]) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())
    assert "event: done" in body
    assert seen and max(seen) == 0, f"connections checked out while streaming: {seen}"
    other = register(client, "eve@example.com")
    assert client.get(f"/api/v1/research/runs/{run['id']}/events",
                      headers=auth_headers(other["access_token"])).status_code == 404


def test_summary_reads_to_the_end_of_a_long_document(client, user, container, monkeypatch):  # type: ignore[no-untyped-def]
    from app.agents.extractive import ExtractiveReasoningEngine

    sections = [f"Section {i}. The Orrin plant logged milestone {i} with output figure {1000 + i} MWh this phase, "
                f"and the engineering team recorded detail number {i} about turbine maintenance and staffing."
                for i in range(1, 41)]
    doc = upload(client, user["headers"], "orrin_long_report.txt", "\n\n".join(sections).encode())
    wait_for_jobs(container)
    with session_factory()() as db:
        last_chunk = max(c.chunk_index for c in db.scalars(select(Chunk).where(Chunk.document_id == doc["id"])))
    assert last_chunk >= 10  # long enough that sampling matters

    received: list[int] = []
    original = ExtractiveReasoningEngine.summarize

    def spy(self, evidence, focus, length):  # type: ignore[no-untyped-def]
        received.extend(e.chunk.chunk_index for e in evidence if e.chunk.document_id == doc["id"])
        return original(self, evidence, focus, length)

    monkeypatch.setattr(ExtractiveReasoningEngine, "summarize", spy)
    run = _run(client, user["headers"], container, question="Summarize the Orrin long report",
               mode="summarize", document_ids=[doc["id"]])
    assert run["status"] == "completed", run["error_message"]
    assert received and max(received) >= last_chunk - 1, (received, last_chunk)
    assert min(received) == 0


RUSSIAN_DOC = ("Годовой отчёт станции Северная.\n\n"
               "В 2024 году станция экспортировала в сеть 96 400 МВт·ч электроэнергии.\n\n"
               "Персонал станции насчитывает 46 инженеров, работающих посменно.")


def test_non_english_document_is_searchable_and_answerable(client, user, container):  # type: ignore[no-untyped-def]
    """Word-based steps (BM25, support checks) used to see only [A-Za-z0-9]: Cyrillic text had no terms."""
    doc = upload(client, user["headers"], "otchet_severnaya.txt", RUSSIAN_DOC.encode("utf-8"))
    wait_for_jobs(container)
    hits = client.post("/api/v1/search", headers=user["headers"],
                       json={"query": "экспортировала электроэнергии", "mode": "keyword", "top_k": 3}).json()
    assert hits["results"] and hits["results"][0]["document_id"] == doc["id"]
    assert "экспортировала" in hits["results"][0]["text"]
    question = "Сколько электроэнергии станция экспортировала в 2024 году?"
    run = _run(client, user["headers"], container, question=question, document_ids=[doc["id"]])
    assert run["status"] == "completed", run["error_message"]
    assert "96 400" in run["answer_markdown"]
    assert "No direct answer" not in run["answer_markdown"]
