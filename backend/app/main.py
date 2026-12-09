"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.exc import DataError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import api_router
from app.core.config import BACKEND_DIR, Settings, get_settings
from app.core.errors import AppError, RateLimitedError
from app.core.logging import configure_logging, request_id_var
from app.core.middleware import RequestContextMiddleware
from app.database.session import init_db, session_scope
from app.models import Document, DocumentStatus, ResearchRun, RunStatus
from app.services.container import Container, build_container, set_container
from app.services.jobs import queue_document, sweep_stale_jobs

logger = logging.getLogger(__name__)

API_DESCRIPTION = """
**NEXUS AI** — an autonomous research agent over your private documents.

* Upload PDF/DOCX/TXT files → they are parsed, chunked, embedded and indexed in Qdrant.
* Search with semantic, keyword (BM25) or hybrid retrieval with reranking.
* Run a multi-step research agent that plans, retrieves, verifies sources and answers with
  citations to real document pages. Watch it live via Server-Sent Events.

Authenticate with `POST /api/v1/auth/login`, then send `Authorization: Bearer <token>`.
"""


def run_migrations(settings: Settings) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


def purge_expired_demos(container: Container) -> None:
    """Delete demo workspaces that expired while the server was down. Never blocks start-up."""
    from app.services.demo import purge_expired_demo_workspaces

    try:
        with session_scope() as db:
            purge_expired_demo_workspaces(db, container)
    except Exception:
        logger.warning("demo_purge_failed", exc_info=True)


def recover_interrupted_work(container: Container) -> None:
    """In inline mode, jobs live in this process: anything 'in flight' at start-up was interrupted."""
    if container.settings.task_backend != "inline":
        return
    with session_scope() as db:
        result = db.execute(update(ResearchRun)
                            .where(ResearchRun.status.in_([RunStatus.QUEUED.value, RunStatus.RUNNING.value]))
                            .values(status=RunStatus.FAILED.value, error_message="Interrupted by a server restart"))
        stale_docs = list(db.scalars(select(Document.id).where(
            Document.status.in_([DocumentStatus.PENDING.value, DocumentStatus.PROCESSING.value]))))
        db.execute(update(Document).where(Document.id.in_(stale_docs)).values(status=DocumentStatus.PENDING.value))
    if result.rowcount:  # type: ignore[attr-defined]
        logger.info("recovered_interrupted_runs", extra={"count": result.rowcount})  # type: ignore[attr-defined]
    for doc_id in stale_docs:
        queue_document(container, doc_id)


async def sweep_jobs_forever(container: Container) -> None:
    """Celery mode: periodically recover jobs the broker lost or a dead worker abandoned."""
    while True:
        try:
            await run_in_threadpool(sweep_stale_jobs, container)
        except Exception:
            logger.warning("job_sweep_failed", exc_info=True)
        await asyncio.sleep(container.settings.job_sweep_interval_seconds)


def _error(status: int, code: str, message: str, details: object = None,
           headers: dict[str, str] | None = None) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "request_id": request_id_var.get(), "details": details}}
    return JSONResponse(body, status_code=status, headers=headers)


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        headers = {"Retry-After": str(exc.retry_after)} if isinstance(exc, RateLimitedError) else None
        if exc.status_code == 401:
            headers = {"WWW-Authenticate": "Bearer"}
        return _error(exc.status_code, exc.code, exc.message, exc.details, headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Echo field locations and messages, never the submitted values (they may contain passwords).
        details = [{"loc": list(e.get("loc", [])), "msg": e.get("msg", ""), "type": e.get("type", "")}
                   for e in exc.errors()]
        return _error(422, "validation_failed", "Request validation failed", details)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return _error(exc.status_code, code, str(exc.detail))

    @app.exception_handler(DataError)
    async def _data_error(_: Request, exc: DataError) -> JSONResponse:
        # The database rejected a value the client sent: a number out of range, or a NUL character in
        # text (PostgreSQL cannot store it). Only the error class is logged, never the value.
        logger.warning("rejected_by_database", extra={"error": type(exc.orig).__name__})
        return _error(422, "invalid_input", "A value in the request is out of range or contains invalid characters")

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        # Fallback only: RequestContextMiddleware answers errors raised by routes, with the request id.
        logger.exception("unhandled_exception", exc_info=exc)
        return _error(500, "internal_error", "An unexpected error occurred")


def create_app(settings: Settings | None = None, container: Container | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    init_db(settings)
    if settings.auto_migrate:
        run_migrations(settings)
    container = container or build_container(settings)
    set_container(container)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        recover_interrupted_work(container)
        purge_expired_demos(container)
        sweeper = (asyncio.create_task(sweep_jobs_forever(container))
                   if settings.task_backend == "celery" else None)
        logger.info("startup_complete", extra={"env": settings.app_env, "llm_provider": settings.llm_provider})
        yield
        if sweeper is not None:
            sweeper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sweeper
        if container.dispatcher is not None:
            container.dispatcher.shutdown()

    app = FastAPI(title="NEXUS AI API", version="1.0.0", description=API_DESCRIPTION, lifespan=lifespan,
                  docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                       allow_headers=["Authorization", "Content-Type", "Last-Event-ID", "X-Request-ID"],
                       expose_headers=["X-Request-ID", "Retry-After", "Content-Disposition"], max_age=600)
    app.add_middleware(RequestContextMiddleware)
    install_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_prefix)
    app.state.container = container
    return app

# Run with:  uvicorn app.main:create_app --factory
# (an app factory keeps import side-effect free for tests, workers and tooling)
