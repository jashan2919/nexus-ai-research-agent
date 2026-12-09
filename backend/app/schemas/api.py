"""Request/response schemas for the public REST API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

# ----------------------------------------------------------------------------- common


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str | None = None
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorBody


# ------------------------------------------------------------------------------- auth


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    full_name: str = Field(default="", max_length=120)

    @field_validator("full_name")
    @classmethod
    def _strip(cls, v: str) -> str:
        return " ".join(v.split())


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class UserOut(ORMModel):
    id: str
    email: str
    full_name: str
    created_at: datetime
    is_demo: bool = False
    demo_expires_at: datetime | None = None


class SuggestedQuestion(BaseModel):
    label: str
    question: str
    mode: str


class DemoInfo(BaseModel):
    enabled: bool
    ttl_minutes: int
    documents: list[str]
    suggested_questions: list[SuggestedQuestion]


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut


# ------------------------------------------------------------------------ collections


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    color: str = Field(default="indigo", pattern=r"^[a-z]{3,16}$")

    @field_validator("name")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("name must not be blank")
        return v


class CollectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    color: str | None = Field(default=None, pattern=r"^[a-z]{3,16}$")


class CollectionOut(ORMModel):
    id: str
    name: str
    description: str
    color: str
    created_at: datetime
    document_count: int = 0
    indexed_count: int = 0


# ------------------------------------------------------------------------- documents


class DocumentOut(ORMModel):
    id: str
    collection_id: str | None
    filename: str
    title: str | None
    file_type: str
    size_bytes: int
    status: str
    error_message: str | None
    page_count: int
    chunk_count: int
    token_count: int
    flagged_chunk_count: int
    chunk_size: int
    chunk_overlap: int
    embedding_model: str | None
    processing_ms: int | None
    created_at: datetime
    updated_at: datetime
    reindex_required: bool = False


class DocumentUpdate(BaseModel):
    collection_id: str | None = None


class ChunkOut(ORMModel):
    id: str
    chunk_index: int
    page_start: int
    page_end: int
    char_start: int
    char_end: int
    section: str | None
    text: str
    token_count: int
    injection_flag: bool


# ---------------------------------------------------------------------------- search


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    mode: Literal["semantic", "keyword", "hybrid"] = "hybrid"
    top_k: int = Field(default=8, ge=1, le=50)
    collection_id: str | None = None
    document_ids: list[str] = Field(default_factory=list, max_length=100)
    rerank: bool = True


class SearchResultOut(BaseModel):
    chunk_id: str
    document_id: str
    document_name: str
    chunk_index: int
    page_start: int
    page_end: int
    section: str | None
    text: str
    score: float
    semantic_score: float | None
    keyword_score: float | None
    semantic_rank: int | None
    keyword_rank: int | None
    fused_score: float
    rerank_score: float | None
    injection_flag: bool


class SearchResponse(BaseModel):
    query: str
    mode: str
    reranker: str | None
    results: list[SearchResultOut]
    timings_ms: dict[str, float]
    candidate_counts: dict[str, int]
    embedding_model: str


# -------------------------------------------------------------------------- research

ResearchMode = Literal["auto", "answer", "research", "compare", "summarize"]


class ResearchRequest(BaseModel):
    question: str = Field(min_length=3, max_length=4000)
    mode: ResearchMode = "auto"
    conversation_id: str | None = None
    collection_id: str | None = None
    document_ids: list[str] = Field(default_factory=list, max_length=50)
    provider: str | None = None
    model: str | None = None
    top_k: int | None = Field(default=None, ge=1, le=25)
    rerank: bool | None = None
    compress: bool | None = None

    @field_validator("question")
    @classmethod
    def _q(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("question is too short")
        return v


class AgentStepOut(ORMModel):
    seq: int
    step_key: str
    phase: str
    status: str
    title: str
    tool: str | None
    detail: dict[str, Any]
    duration_ms: int | None
    created_at: datetime


class ResearchRunSummary(ORMModel):
    id: str
    conversation_id: str | None
    question: str
    mode: str
    status: str
    provider: str
    model: str
    confidence: str | None
    support_score: float | None
    latency_ms: int | None
    input_tokens: int
    output_tokens: int
    created_at: datetime
    finished_at: datetime | None


class ResearchRunOut(ResearchRunSummary):
    collection_id: str | None
    document_ids: list[str]
    options: dict[str, Any]
    answer_markdown: str | None
    result: dict[str, Any] | None
    citations: list[dict[str, Any]]
    error_message: str | None
    llm_calls: int
    tool_calls: int
    started_at: datetime | None
    steps: list[AgentStepOut] = []
    report_id: str | None = None


# --------------------------------------------------------------------- conversations


class MessageOut(ORMModel):
    id: str
    role: str
    content: str
    run_id: str | None
    created_at: datetime


class ConversationOut(ORMModel):
    id: str
    title: str
    collection_id: str | None
    created_at: datetime
    updated_at: datetime
    run_count: int = 0
    last_question: str | None = None


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]
    runs: list[ResearchRunSummary]


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


# --------------------------------------------------------------------------- reports


class ReportCreate(BaseModel):
    run_id: str
    title: str | None = Field(default=None, max_length=300)


class ReportSummaryOut(ORMModel):
    id: str
    run_id: str | None
    title: str
    summary: str
    meta: dict[str, Any]
    created_at: datetime


class ReportOut(ReportSummaryOut):
    content_markdown: str
    citations: list[dict[str, Any]]


# -------------------------------------------------------------------------- settings


class UserSettingsOut(BaseModel):
    llm_provider: str
    llm_model: str
    search_mode: Literal["semantic", "keyword", "hybrid"]
    top_k: int
    rerank_enabled: bool
    compression_enabled: bool
    chunk_size: int
    chunk_overlap: int


class UserSettingsUpdate(BaseModel):
    llm_provider: str | None = Field(default=None, max_length=32)
    llm_model: str | None = Field(default=None, max_length=100)
    search_mode: Literal["semantic", "keyword", "hybrid"] | None = None
    top_k: int | None = Field(default=None, ge=1, le=25)
    rerank_enabled: bool | None = None
    compression_enabled: bool | None = None
    chunk_size: int | None = Field(default=None, ge=128, le=1500)
    chunk_overlap: int | None = Field(default=None, ge=0, le=400)


class ServerCapabilities(BaseModel):
    llm_provider_default: str
    available_models: dict[str, list[str]]
    providers_configured: dict[str, bool]
    demo_mode: bool
    embedding_model: str
    embedding_semantic: bool
    reranker: str
    vector_store: str
    task_backend: str
    max_upload_mb: int
    allowed_file_types: list[str]
    injection_policy: str


class SettingsResponse(BaseModel):
    user: UserSettingsOut
    server: ServerCapabilities


# ------------------------------------------------------------------------- dashboard


class ActivityItem(BaseModel):
    type: Literal["document", "research", "report"]
    id: str
    title: str
    status: str | None
    created_at: datetime


class DashboardStats(BaseModel):
    documents_total: int
    documents_indexed: int
    documents_processing: int
    documents_failed: int
    collections: int
    chunks: int
    research_sessions: int
    research_runs: int
    runs_completed: int
    reports: int
    tokens_used: int
    avg_latency_ms: int | None
    recent_activity: list[ActivityItem]
    processing_queue: list[DocumentOut]
