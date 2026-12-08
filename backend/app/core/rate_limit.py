"""Rate limiting.

Two interchangeable backends:

* ``InMemoryRateLimiter`` – sliding-window log per key; correct for a single
  API process (local development, tests).
* ``RedisRateLimiter`` – fixed-window counters shared across processes and
  replicas (production / Docker).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    remaining: int
    retry_after: int


class RateLimiter(Protocol):
    def hit(self, key: str, limit: int, window_seconds: int) -> RateLimitResult: ...

    def reset(self) -> None: ...


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: int) -> RateLimitResult:
        now = time.monotonic()
        with self._lock:
            events = self._events.setdefault(key, deque())
            cutoff = now - window_seconds
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                retry_after = max(1, int(events[0] + window_seconds - now) + 1)
                return RateLimitResult(False, 0, retry_after)
            events.append(now)
            # Opportunistic cleanup to bound memory.
            if len(self._events) > 10_000:
                for stale in [k for k, v in self._events.items() if not v]:
                    del self._events[stale]
            return RateLimitResult(True, limit - len(events), 0)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


class RedisRateLimiter:
    def __init__(self, redis_url: str, prefix: str = "nexus:rl") -> None:
        import redis  # imported lazily so local mode has no Redis dependency at import time

        self._redis = redis.Redis.from_url(redis_url, socket_timeout=2, socket_connect_timeout=2)
        self._prefix = prefix

    def hit(self, key: str, limit: int, window_seconds: int) -> RateLimitResult:
        window = int(time.time() // window_seconds)
        redis_key = f"{self._prefix}:{key}:{window}"
        try:
            pipe = self._redis.pipeline()
            pipe.incr(redis_key)
            pipe.expire(redis_key, window_seconds + 1)
            count, _ = pipe.execute()
        except Exception:  # noqa: BLE001 - fail open: rate limiting must not take the API down
            return RateLimitResult(True, limit, 0)
        if int(count) > limit:
            retry_after = window_seconds - int(time.time() % window_seconds)
            return RateLimitResult(False, 0, max(1, retry_after))
        return RateLimitResult(True, limit - int(count), 0)

    def reset(self) -> None:
        for key in self._redis.scan_iter(f"{self._prefix}:*"):
            self._redis.delete(key)
