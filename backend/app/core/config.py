"""Application configuration.

All configuration is read from environment variables (or a ``.env`` file).
Secrets (JWT key, LLM API keys) are only ever read here and are never
returned by any API endpoint.
"""

from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = BACKEND_DIR / "data"

LLMProvider = Literal["demo", "anthropic", "openai"]
EmbeddingProvider = Literal["hash", "fastembed", "openai"]
RerankerKind = Literal["heuristic", "cross-encoder", "none"]
TaskBackend = Literal["inline", "celery"]
SearchMode = Literal["semantic", "keyword", "hybrid"]

_logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(BACKEND_DIR.parent / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application -------------------------------------------------------
    app_name: str = "NEXUS AI"
    app_env: Literal["development", "test", "production"] = "development"
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"
    log_json: bool = True
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    auto_migrate: bool = True

    # --- Security ----------------------------------------------------------
    secret_key: SecretStr = SecretStr("")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=120, ge=5, le=60 * 24 * 7)
    password_min_length: int = 10

    rate_limit_enabled: bool = True
    rate_limit_auth_per_minute: int = 10
    rate_limit_upload_per_minute: int = 30
    rate_limit_research_per_minute: int = 20
    rate_limit_default_per_minute: int = 240
    rate_limit_demo_per_minute: int = 3

    # --- Public demo: "Try the demo" creates a temporary, isolated workspace with sample documents
    demo_enabled: bool = True
    demo_ttl_minutes: int = Field(default=240, ge=10, le=60 * 24 * 7)  # the workspace and its token expire
    demo_max_active: int = Field(default=50, ge=1, le=10_000)  # concurrent demo workspaces

    # --- Storage -----------------------------------------------------------
    data_dir: Path = DEFAULT_DATA_DIR
    database_url: str = ""
    upload_dir: Path | None = None
    max_upload_mb: int = Field(default=25, ge=1, le=500)

    # --- Vector store ------------------------------------------------------
    qdrant_url: str | None = None
    qdrant_api_key: SecretStr | None = None
    qdrant_path: Path | None = None  # embedded mode location (used when no URL)
    qdrant_collection_prefix: str = "nexus"

    # --- Background processing --------------------------------------------
    task_backend: TaskBackend = "inline"
    redis_url: str | None = None
    inline_workers: int = Field(default=4, ge=1, le=32)
    # Celery mode only: a periodic sweep recovers jobs the broker lost or a dead worker abandoned
    # (app/services/jobs.py). Waiting jobs are re-queued, abandoned ones are marked failed.
    job_sweep_interval_seconds: int = Field(default=300, ge=10)
    job_requeue_after_minutes: int = Field(default=30, ge=1)
    job_stale_after_minutes: int = Field(default=60, ge=1)
    job_give_up_after_hours: int = Field(default=24, ge=1)

    # --- LLM ---------------------------------------------------------------
    llm_provider: LLMProvider = "demo"
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-opus-5-5"
    anthropic_models: str = "claude-opus-5-5,claude-sonnet-5-5,claude-haiku-5-5"
    # Empty string omits the parameter (for older models that do not accept ``effort``).
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max", ""] = "medium"
    anthropic_refusal_fallback: bool = True
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-5-mini"
    openai_models: str = "gpt-5-mini,gpt-5"
    llm_max_output_tokens: int = Field(default=16000, ge=256, le=64000)
    llm_timeout_seconds: float = Field(default=120.0, ge=5.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)

    # --- Embeddings --------------------------------------------------------
    embedding_provider: EmbeddingProvider = "hash"
    embedding_model: str = ""  # provider default when empty
    embedding_dimension: int = Field(default=768, ge=64, le=4096)  # hash provider only
    embedding_batch_size: int = Field(default=64, ge=1, le=2048)

    # --- Retrieval / RAG ---------------------------------------------------
    chunk_size: int = Field(default=350, ge=64, le=2000)
    chunk_overlap: int = Field(default=60, ge=0, le=500)
    retrieval_top_k: int = Field(default=8, ge=1, le=50)
    retrieval_candidate_k: int = Field(default=30, ge=5, le=200)
    default_search_mode: SearchMode = "hybrid"
    rrf_k: int = 60
    semantic_weight: float = 1.0
    keyword_weight: float = 1.0
    reranker: RerankerKind = "heuristic"
    cross_encoder_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    context_token_budget: int = Field(default=3500, ge=500, le=100000)
    injection_policy: Literal["redact", "flag"] = "redact"

    # --- Agent -------------------------------------------------------------
    agent_max_subtasks: int = Field(default=5, ge=1, le=10)
    agent_max_followups: int = Field(default=2, ge=0, le=5)
    agent_tool_retries: int = Field(default=2, ge=0, le=5)
    agent_verify_with_llm: bool = False

    @model_validator(mode="after")
    def _finalise(self) -> Settings:
        self.data_dir = Path(self.data_dir)
        if not self.database_url:
            self.database_url = f"sqlite:///{(self.data_dir / 'nexus.db').as_posix()}"
        if self.upload_dir is None:
            self.upload_dir = self.data_dir / "uploads"
        if self.qdrant_path is None and not self.qdrant_url:
            self.qdrant_path = self.data_dir / "qdrant"

        key = self.secret_key.get_secret_value()
        if self.app_env == "production":
            if len(key) < 32:
                raise ValueError("SECRET_KEY must be set to at least 32 characters in production")
            if self.llm_provider == "anthropic" and not self.anthropic_api_key:
                raise ValueError("ANTHROPIC_API_KEY is required when LLM_PROVIDER=anthropic")
            if self.llm_provider == "openai" and not self.openai_api_key:
                raise ValueError("OPENAI_API_KEY is required when LLM_PROVIDER=openai")
        elif not key:
            # Development/test convenience: an ephemeral key. Tokens become invalid on restart.
            self.secret_key = SecretStr(secrets.token_urlsafe(48))
            _logger.warning("SECRET_KEY not set; generated an ephemeral development key")

        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")
        if self.task_backend == "celery" and not self.redis_url:
            raise ValueError("REDIS_URL is required when TASK_BACKEND=celery")
        return self

    # --- Derived helpers ---------------------------------------------------
    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def available_models(self) -> dict[str, list[str]]:
        """Models a user may select, grouped by provider. Only configured providers are listed."""
        models: dict[str, list[str]] = {"demo": ["extractive-demo"]}
        if self.anthropic_api_key:
            models["anthropic"] = _split(self.anthropic_models) or [self.anthropic_model]
        if self.openai_api_key:
            models["openai"] = _split(self.openai_models) or [self.openai_model]
        return models

    def default_model_for(self, provider: str) -> str:
        if provider == "anthropic":
            return self.anthropic_model
        if provider == "openai":
            return self.openai_model
        return "extractive-demo"


def _split(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
