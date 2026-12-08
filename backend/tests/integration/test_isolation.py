"""Multi-tenant isolation: one user must never see, search, cite or infer another user's data."""

from __future__ import annotations

import pytest

from app.rag.vector_store import VectorRecord
from tests.conftest import ENERGY_DOC, auth_headers, register, upload, wait_for_jobs

pytestmark = pytest.mark.integration


@pytest.fixture
def two_users(client, container):  # type: ignore[no-untyped-def]
    alice = register(client, "alice@example.com")
    bob = register(client, "bob@example.com")
    a_headers, b_headers = auth_headers(alice["access_token"]), auth_headers(bob["access_token"])
    doc = upload(client, a_headers, "alice_private.txt", ENERGY_DOC.encode())
    wait_for_jobs(container)
    run = client.post("/api/v1/research/runs", headers=a_headers,
                      json={"question": "How much storage did Helios Grid deploy?"}).json()
    wait_for_jobs(container)
    return {"a": a_headers, "b": b_headers, "doc": doc["id"], "run": run["id"],
            "conv": run["conversation_id"], "b_id": bob["user"]["id"]}


def test_foreign_resources_are_404(client, two_users):  # type: ignore[no-untyped-def]
    b, doc, run = two_users["b"], two_users["doc"], two_users["run"]
    for path in [f"/api/v1/documents/{doc}", f"/api/v1/documents/{doc}/chunks", f"/api/v1/documents/{doc}/file",
                 f"/api/v1/research/runs/{run}", f"/api/v1/research/runs/{run}/events",
                 f"/api/v1/conversations/{two_users['conv']}"]:
        assert client.get(path, headers=b).status_code == 404, path
    assert client.delete(f"/api/v1/documents/{doc}", headers=b).status_code == 404
    assert client.post(f"/api/v1/documents/{doc}/reindex", headers=b).status_code == 404
    assert client.post(f"/api/v1/research/runs/{run}/cancel", headers=b).status_code == 404
    assert client.post("/api/v1/reports", headers=b, json={"run_id": run}).status_code == 404
    # A report Alice saved is just as invisible: read, export (both formats) and delete.
    report = client.post("/api/v1/reports", headers=two_users["a"], json={"run_id": run})
    assert report.status_code == 201
    rid = report.json()["id"]
    for path in [f"/api/v1/reports/{rid}", f"/api/v1/reports/{rid}/export?format=md",
                 f"/api/v1/reports/{rid}/export?format=pdf"]:
        assert client.get(path, headers=b).status_code == 404, path
    assert client.delete(f"/api/v1/reports/{rid}", headers=b).status_code == 404
    assert client.get("/api/v1/reports", headers=b).json() == []
    assert client.get(f"/api/v1/reports/{rid}", headers=two_users["a"]).status_code == 200


def test_lists_and_search_are_scoped(client, two_users):  # type: ignore[no-untyped-def]
    b = two_users["b"]
    assert client.get("/api/v1/documents", headers=b).json()["total"] == 0
    assert client.get("/api/v1/research/runs", headers=b).json() == []
    assert client.get("/api/v1/conversations", headers=b).json() == []
    for mode in ("semantic", "keyword", "hybrid"):
        results = client.post("/api/v1/search", headers=b, json={"query": "Helios Grid battery storage",
                                                                 "mode": mode}).json()["results"]
        assert results == [], mode
    stats = client.get("/api/v1/dashboard", headers=b).json()
    assert stats["documents_total"] == 0 and stats["chunks"] == 0


def test_cannot_target_foreign_documents_in_requests(client, two_users):  # type: ignore[no-untyped-def]
    b, doc = two_users["b"], two_users["doc"]
    search = client.post("/api/v1/search", headers=b, json={"query": "storage", "document_ids": [doc]})
    assert search.status_code == 400
    research = client.post("/api/v1/research/runs", headers=b,
                           json={"question": "What is in this document?", "document_ids": [doc]})
    assert research.status_code == 400


def test_vector_store_enforces_owner_filter(container, two_users):  # type: ignore[no-untyped-def]
    store = container.vector_store
    vector = container.embedder.embed_query("Helios Grid battery storage")
    assert store.search(vector, two_users["b_id"], limit=10) == []
    with pytest.raises(ValueError):
        store.search(vector, "", limit=10)
    # Even a vector planted with another owner's document id is filtered by owner.
    store.upsert([VectorRecord("00000000-0000-0000-0000-000000000001", vector,
                               {"owner_id": "someone-else", "document_id": two_users["doc"]})])
    hits = store.search(vector, two_users["b_id"], limit=10, document_ids=[two_users["doc"]])
    assert hits == []


def test_foreign_collections_cannot_be_seen_used_or_changed(client, two_users):  # type: ignore[no-untyped-def]
    a, b = two_users["a"], two_users["b"]
    col = client.post("/api/v1/collections", headers=a, json={"name": "Alice only"}).json()["id"]
    assert client.get("/api/v1/collections", headers=b).json() == []
    assert client.patch(f"/api/v1/collections/{col}", headers=b, json={"name": "mine now"}).status_code == 404
    assert client.delete(f"/api/v1/collections/{col}", headers=b).status_code == 404
    # Bob cannot file his own document into Alice's collection, upload into it, or scope a search or run to it.
    own = client.post("/api/v1/documents", headers=b, files={"file": ("bob.txt", b"Bob's own notes about storage.")})
    assert own.status_code == 202
    assert client.patch(f"/api/v1/documents/{own.json()['id']}", headers=b,
                        json={"collection_id": col}).status_code == 404
    upload = client.post("/api/v1/documents", headers=b, data={"collection_id": col},
                         files={"file": ("bob2.txt", b"More notes.")})
    assert upload.status_code == 404
    assert client.post("/api/v1/search", headers=b, json={"query": "storage", "collection_id": col}).status_code == 404
    assert client.post("/api/v1/research/runs", headers=b,
                       json={"question": "What is stored here?", "collection_id": col}).status_code == 404
    # Alice's collection is untouched.
    assert client.get("/api/v1/collections", headers=a).json()[0]["name"] == "Alice only"


@pytest.mark.parametrize("bob_has_documents", [False, True])
def test_foreign_conversations_cannot_be_renamed_deleted_or_continued(client, container, two_users,  # type: ignore[no-untyped-def]
                                                                      bob_has_documents):
    b, conv = two_users["b"], two_users["conv"]
    if bob_has_documents:  # so the run's own scope check would pass and only ownership can refuse it
        upload(client, b, "bob.txt", ENERGY_DOC.encode())
        wait_for_jobs(container)
    assert client.patch(f"/api/v1/conversations/{conv}", headers=b, json={"title": "hijacked"}).status_code == 404
    assert client.delete(f"/api/v1/conversations/{conv}", headers=b).status_code == 404
    follow_up = client.post("/api/v1/research/runs", headers=b,
                            json={"question": "And what about the battery?", "conversation_id": conv})
    assert follow_up.status_code == 404
    assert client.get(f"/api/v1/conversations/{conv}", headers=two_users["a"]).json()["title"] != "hijacked"
