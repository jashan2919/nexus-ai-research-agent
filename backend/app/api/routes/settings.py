from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import container_dep, get_current_user
from app.core.errors import BadRequestError
from app.database.session import get_db
from app.models import User
from app.rag.parsing import SUPPORTED_TYPES
from app.schemas.api import ServerCapabilities, SettingsResponse, UserSettingsUpdate
from app.services.container import Container
from app.services.preferences import effective_prefs, get_prefs

router = APIRouter(prefix="/settings", tags=["settings"])


def capabilities(container: Container) -> ServerCapabilities:
    s = container.settings
    available = s.available_models()
    return ServerCapabilities(
        llm_provider_default=s.llm_provider if s.llm_provider in available else "demo",
        available_models=available,
        providers_configured={"anthropic": bool(s.anthropic_api_key), "openai": bool(s.openai_api_key),
                              "demo": True},
        demo_mode=set(available) == {"demo"},
        embedding_model=container.embedder.name,
        embedding_semantic=container.embedder.is_semantic,
        reranker=container.reranker.name,
        vector_store="qdrant-server" if s.qdrant_url else "qdrant-embedded",
        task_backend=s.task_backend,
        max_upload_mb=s.max_upload_mb,
        allowed_file_types=sorted(SUPPORTED_TYPES),
        injection_policy=s.injection_policy,
    )


@router.get("", response_model=SettingsResponse, summary="User preferences and server capabilities (no secrets)")
def get_settings(user: User = Depends(get_current_user), db: Session = Depends(get_db),
                 container: Container = Depends(container_dep)) -> SettingsResponse:
    return SettingsResponse(user=effective_prefs(container.settings, get_prefs(db, user)),
                            server=capabilities(container))


@router.put("", response_model=SettingsResponse, summary="Update research preferences")
def update_settings(body: UserSettingsUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                    container: Container = Depends(container_dep)) -> SettingsResponse:
    prefs = get_prefs(db, user)
    data = body.model_dump(exclude_unset=True)
    available = container.settings.available_models()
    if "llm_provider" in data and data["llm_provider"] is not None:
        if data["llm_provider"] not in available:
            raise BadRequestError(f"Provider '{data['llm_provider']}' is not configured on this server")
        provider = data["llm_provider"]
        model = data.get("llm_model") or container.settings.default_model_for(provider)
        if model not in available[provider]:
            raise BadRequestError(f"Model '{model}' is not available for provider '{provider}'")
        prefs.llm_provider, prefs.llm_model = provider, model
    elif data.get("llm_model"):
        raise BadRequestError("llm_model requires llm_provider")
    for field in ("search_mode", "top_k", "rerank_enabled", "compression_enabled", "chunk_size", "chunk_overlap"):
        if field in data and data[field] is not None:
            setattr(prefs, field, data[field])
    size = prefs.chunk_size or container.settings.chunk_size
    overlap = prefs.chunk_overlap if prefs.chunk_overlap is not None else container.settings.chunk_overlap
    if overlap >= size // 2 + 1:
        raise BadRequestError("chunk_overlap must be at most half of chunk_size")
    db.commit()
    return SettingsResponse(user=effective_prefs(container.settings, prefs), server=capabilities(container))
