from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.deps import container_dep
from app.database.session import ping_database
from app.services.container import Container

router = APIRouter(tags=["health"])


@router.get("/health", summary="Liveness probe")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready", summary="Readiness probe: database, vector store and queue connectivity")
def ready(container: Container = Depends(container_dep)) -> JSONResponse:
    checks: dict[str, Any] = {"database": ping_database(), "vector_store": container.vector_store.ping()}
    if container.settings.redis_url:
        try:
            import redis

            checks["redis"] = bool(redis.Redis.from_url(container.settings.redis_url, socket_timeout=2).ping())
        except Exception:  # noqa: BLE001
            checks["redis"] = False
    healthy = all(checks.values())
    body = {"status": "ready" if healthy else "degraded", "checks": checks,
            "llm_provider": container.settings.llm_provider, "embedding_model": container.embedder.name}
    return JSONResponse(body, status_code=200 if healthy else 503)
