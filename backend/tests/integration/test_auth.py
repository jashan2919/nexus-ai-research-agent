from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from tests.conftest import auth_headers, register

pytestmark = pytest.mark.integration


def test_register_login_and_me(client):  # type: ignore[no-untyped-def]
    data = register(client, "Bob@Example.com")
    assert data["token_type"] == "bearer" and data["expires_in"] > 0
    assert data["user"]["email"] == "bob@example.com"
    assert "hashed_password" not in data["user"]
    login = client.post("/api/v1/auth/login", json={"email": "BOB@example.com", "password": "correct-horse-42"})
    assert login.status_code == 200
    me = client.get("/api/v1/auth/me", headers=auth_headers(login.json()["access_token"]))
    assert me.status_code == 200 and me.json()["email"] == "bob@example.com"


def test_duplicate_email_conflicts(client):  # type: ignore[no-untyped-def]
    register(client)
    response = client.post("/api/v1/auth/register", json={"email": "alice@example.com", "password": "another-pass-99"})
    assert response.status_code == 409


@pytest.mark.parametrize("password", ["short1", "nodigitsatall", "1234567890123"])
def test_weak_passwords_rejected(client, password):  # type: ignore[no-untyped-def]
    response = client.post("/api/v1/auth/register", json={"email": "x@example.com", "password": password})
    assert response.status_code == 422
    assert password not in response.text  # never echo submitted secrets


def test_wrong_password_and_unknown_user_look_identical(client):  # type: ignore[no-untyped-def]
    register(client)
    wrong = client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "wrong-password-1"})
    unknown = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong-password-1"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]
    assert wrong.headers.get("www-authenticate") == "Bearer"


def test_protected_routes_require_token(client):  # type: ignore[no-untyped-def]
    for method, path in [("get", "/api/v1/documents"), ("get", "/api/v1/dashboard"), ("post", "/api/v1/search"),
                         ("get", "/api/v1/research/runs"), ("get", "/api/v1/settings"), ("get", "/api/v1/reports")]:
        response = getattr(client, method)(path)
        assert response.status_code == 401, path


def test_tampered_expired_and_wrong_alg_tokens_rejected(client, settings):  # type: ignore[no-untyped-def]
    data = register(client)
    token = data["access_token"]
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    assert client.get("/api/v1/auth/me", headers=auth_headers(tampered)).status_code == 401

    key = settings.secret_key.get_secret_value()
    now = datetime.now(UTC)
    expired = jwt.encode({"sub": data["user"]["id"], "iat": now - timedelta(hours=2), "exp": now - timedelta(hours=1),
                          "type": "access", "iss": "nexus-ai"}, key, algorithm="HS256")
    response = client.get("/api/v1/auth/me", headers=auth_headers(expired))
    assert response.status_code == 401 and "expired" in response.json()["error"]["message"].lower()

    unsigned = jwt.encode({"sub": data["user"]["id"], "iat": now, "exp": now + timedelta(hours=1), "type": "access",
                           "iss": "nexus-ai"}, None, algorithm="none")
    assert client.get("/api/v1/auth/me", headers=auth_headers(unsigned)).status_code == 401

    wrong_type = jwt.encode({"sub": data["user"]["id"], "iat": now, "exp": now + timedelta(hours=1),
                             "type": "refresh", "iss": "nexus-ai"}, key, algorithm="HS256")
    assert client.get("/api/v1/auth/me", headers=auth_headers(wrong_type)).status_code == 401


def test_login_rate_limit(settings, container):  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings.rate_limit_enabled = True
    settings.rate_limit_auth_per_minute = 3
    with TestClient(create_app(settings, container)) as c:
        codes = [c.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "whatever-123"}).status_code
                 for _ in range(5)]
    assert codes[:3] == [401, 401, 401]
    assert codes[3] == 429


def test_auth_limits_are_per_ip_even_with_a_token(settings, container):  # type: ignore[no-untyped-def]
    """A bearer token must not open a fresh bucket on login/register/demo: otherwise every new
    account or demo workspace would buy another round of password guesses."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings.rate_limit_enabled = True
    settings.rate_limit_auth_per_minute = 2
    with TestClient(create_app(settings, container)) as c:
        token = c.post("/api/v1/auth/register", json={"email": "first@example.com", "password": "correct-horse-42",
                                                      "full_name": "First"}).json()["access_token"]
        headers = auth_headers(token)
        codes = [c.post("/api/v1/auth/login", headers=headers,
                        json={"email": "first@example.com", "password": "wrong-password-1"}).status_code
                 for _ in range(3)]
        registered = c.post("/api/v1/auth/register", headers=headers,
                            json={"email": "second@example.com", "password": "correct-horse-42", "full_name": "S"})
    assert codes == [401, 429, 429]
    assert registered.status_code == 429


def test_security_headers_and_request_id(client):  # type: ignore[no-untyped-def]
    response = client.get("/api/v1/health", headers={"X-Request-ID": "test-request-0001"})
    assert response.headers["x-request-id"] == "test-request-0001"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    bad = client.get("/api/v1/health", headers={"X-Request-ID": "<script>"})
    assert bad.headers["x-request-id"] != "<script>"


def test_health_endpoints(client):  # type: ignore[no-untyped-def]
    assert client.get("/api/v1/health").json() == {"status": "ok"}
    ready = client.get("/api/v1/health/ready")
    assert ready.status_code == 200 and ready.json()["checks"] == {"database": True, "vector_store": True}


def test_settings_never_expose_secrets(client, user):  # type: ignore[no-untyped-def]
    body = client.get("/api/v1/settings", headers=user["headers"]).json()
    text = str(body).lower()
    assert "api_key" not in text and "secret" not in text
    assert body["server"]["demo_mode"] is True
    assert body["user"]["llm_provider"] == "demo"
    bad = client.put("/api/v1/settings", headers=user["headers"], json={"llm_provider": "anthropic"})
    assert bad.status_code == 400  # not configured on this server
    ok = client.put("/api/v1/settings", headers=user["headers"], json={"top_k": 5, "search_mode": "keyword"})
    assert ok.status_code == 200 and ok.json()["user"]["top_k"] == 5
