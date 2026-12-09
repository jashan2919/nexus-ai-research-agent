"""Bad client input gets a 4xx answer, never a 500; a real 500 still carries the request id and headers."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import DataError

from app.api.routes.research import _event_id
from app.schemas.api import ConversationUpdate

pytestmark = pytest.mark.integration

HUGE = "99999999999999999999"
NUL = chr(0)


@pytest.mark.parametrize("url", [
    f"/api/v1/documents?offset={HUGE}",
    f"/api/v1/documents/any-id/chunks?offset={HUGE}",
    f"/api/v1/documents/any-id/chunks?page={HUGE}",
    f"/api/v1/research/runs?offset={HUGE}",
    f"/api/v1/research/runs/any-id/events?after={HUGE}",
    f"/api/v1/conversations?offset={HUGE}",
    f"/api/v1/reports?offset={HUGE}",
])
def test_oversized_integers_are_rejected(client, user, url):  # type: ignore[no-untyped-def]
    response = client.get(url, headers=user["headers"])
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_failed"


@pytest.mark.parametrize("path, body", [
    ("/api/v1/collections", {"name": f"bad{NUL}name"}),
    ("/api/v1/collections", {"name": "ok", "description": f"x{NUL}"}),
    ("/api/v1/research/runs", {"question": f"What is {NUL} this?"}),
    ("/api/v1/search", {"query": "solar", "document_ids": [f"id{NUL}"]}),
])
def test_nul_characters_are_rejected(client, user, path, body):  # type: ignore[no-untyped-def]
    response = client.post(path, json=body, headers=user["headers"])
    assert response.status_code == 422, response.text
    assert "NUL" in response.text


def test_blank_collection_name_is_rejected_on_update(client, user):  # type: ignore[no-untyped-def]
    created = client.post("/api/v1/collections", json={"name": "Reports"}, headers=user["headers"]).json()
    response = client.patch(f"/api/v1/collections/{created['id']}", json={"name": "   "}, headers=user["headers"])
    assert response.status_code == 422, response.text
    renamed = client.patch(f"/api/v1/collections/{created['id']}", json={"name": "  Q3   reports "},
                           headers=user["headers"])
    assert renamed.status_code == 200 and renamed.json()["name"] == "Q3 reports"


def test_blank_conversation_title_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ConversationUpdate(title="   ")
    assert ConversationUpdate(title="  Budget   review ").title == "Budget review"


@pytest.mark.parametrize("header, expected", [
    (None, 0), ("", 0), ("12", 12), ("²", 0), ("-3", 0), (HUGE, 0), ("007", 7),
])
def test_last_event_id_header_is_parsed_safely(header, expected) -> None:  # type: ignore[no-untyped-def]
    assert _event_id(header) == expected


def test_unhandled_error_keeps_request_id_and_security_headers(app, client):  # type: ignore[no-untyped-def]
    def boom() -> None:
        raise RuntimeError("simulated bug")

    app.add_api_route("/api/v1/_test/boom", boom)
    response = client.get("/api/v1/_test/boom", headers={"X-Request-ID": "req-12345678"})
    assert response.status_code == 500
    assert response.json()["error"] == {"code": "internal_error", "message": "An unexpected error occurred",
                                        "request_id": "req-12345678", "details": None}
    assert response.headers["x-request-id"] == "req-12345678"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert "simulated bug" not in response.text


def test_database_rejection_is_a_client_error(app, client):  # type: ignore[no-untyped-def]
    def rejected() -> None:  # what psycopg raises for NUL in text or an out-of-range number
        raise DataError("SELECT 1", {}, ValueError("A string literal cannot contain NUL (0x00) characters."))

    app.add_api_route("/api/v1/_test/rejected", rejected)
    response = client.get("/api/v1/_test/rejected")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"
    assert response.headers["x-request-id"]
