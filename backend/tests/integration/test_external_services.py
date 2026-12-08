"""The Redis-backed rate limiter, against a real Redis server.

Skipped unless ``NEXUS_TEST_REDIS_URL`` is set, e.g. ``redis://localhost:6379/15`` (CI sets it).
Every test writes under its own key prefix and deletes it afterwards, so a shared Redis is safe.
PostgreSQL and the Qdrant server are covered by running the whole suite with
``NEXUS_TEST_DATABASE_URL`` / ``NEXUS_TEST_QDRANT_URL`` (see ``tests/conftest.py``).
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from app.core.config import Settings
from app.core.rate_limit import RedisRateLimiter
from app.main import create_app
from app.services.container import build_container, set_container

pytestmark = pytest.mark.integration

REDIS_URL = os.environ.get("NEXUS_TEST_REDIS_URL") or None
needs_redis = pytest.mark.skipif(not REDIS_URL, reason="set NEXUS_TEST_REDIS_URL to run against a Redis server")


@pytest.fixture
def prefix() -> Iterator[str]:
    value = f"nexus-test:{uuid.uuid4().hex[:12]}"
    yield value
    if REDIS_URL:
        RedisRateLimiter(REDIS_URL, prefix=value).reset()


def _clear_of_window_edge(window: int = 60, margin: float = 5.0) -> None:
    """The limiter uses fixed windows; never start a counting test just before one rolls over."""
    remaining = window - time.time() % window
    if remaining < margin:
        time.sleep(remaining + 0.2)


@needs_redis
def test_counts_blocks_and_expires_per_key(prefix: str) -> None:
    import redis

    assert REDIS_URL
    limiter = RedisRateLimiter(REDIS_URL, prefix=prefix)
    _clear_of_window_edge()
    assert [limiter.hit("alice", 3, 60).remaining for _ in range(3)] == [2, 1, 0]
    blocked = limiter.hit("alice", 3, 60)
    assert not blocked.allowed and 1 <= blocked.retry_after <= 60
    assert limiter.hit("bob", 3, 60).allowed  # keys are independent
    keys = list(redis.Redis.from_url(REDIS_URL).scan_iter(f"{prefix}:*"))
    assert len(keys) == 2
    ttls = [redis.Redis.from_url(REDIS_URL).ttl(k) for k in keys]
    assert all(0 < ttl <= 61 for ttl in ttls), ttls  # counters expire with their window


@needs_redis
def test_limit_is_shared_between_replicas(prefix: str) -> None:
    """Two limiters with separate connections stand in for two API processes."""
    assert REDIS_URL
    replica_a, replica_b = RedisRateLimiter(REDIS_URL, prefix=prefix), RedisRateLimiter(REDIS_URL, prefix=prefix)
    _clear_of_window_edge()
    results = [(replica_a if i % 2 == 0 else replica_b).hit("ip:203.0.113.7", 4, 60).allowed for i in range(6)]
    assert results == [True, True, True, True, False, False]


def test_fails_open_when_redis_is_unreachable() -> None:
    """An outage of the limiter's store must not take the API down with it."""
    limiter = RedisRateLimiter("redis://127.0.0.1:1/0", prefix="nexus-test:down")
    result = limiter.hit("anyone", 1, 60)
    assert result.allowed


@needs_redis
def test_api_answers_429_with_retry_after_from_redis(settings: Settings, prefix: str) -> None:
    assert REDIS_URL
    limited = settings.model_copy(update={"rate_limit_enabled": True, "rate_limit_auth_per_minute": 3})
    container = build_container(limited, qdrant_client=QdrantClient(":memory:"))
    container.rate_limiter = RedisRateLimiter(REDIS_URL, prefix=prefix)
    try:
        with TestClient(create_app(limited, container)) as client:
            _clear_of_window_edge()
            login = {"email": "nobody@example.com", "password": "wrong-password-1"}
            codes = [client.post("/api/v1/auth/login", json=login).status_code for _ in range(4)]
            assert codes == [401, 401, 401, 429]
            response = client.post("/api/v1/auth/login", json=login)
            assert response.status_code == 429
            assert 1 <= int(response.headers["Retry-After"]) <= 60
            assert response.json()["error"]["code"] == "rate_limited"
    finally:
        set_container(None)
        if container.dispatcher is not None:
            container.dispatcher.shutdown()
