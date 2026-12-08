"""Per-user research preferences, resolved against server capabilities."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.llm.factory import resolve_model
from app.models import User, UserSettings
from app.schemas.api import UserSettingsOut


def get_prefs(db: Session, user: User) -> UserSettings:
    prefs = db.get(UserSettings, user.id)
    if prefs is None:
        prefs = UserSettings(user_id=user.id)
        db.add(prefs)
        db.commit()
    return prefs


def effective_prefs(settings: Settings, prefs: UserSettings) -> UserSettingsOut:
    provider, model = resolve_model(settings, prefs.llm_provider, prefs.llm_model)
    return UserSettingsOut(
        llm_provider=provider, llm_model=model, search_mode=prefs.search_mode,  # type: ignore[arg-type]
        top_k=prefs.top_k, rerank_enabled=prefs.rerank_enabled, compression_enabled=prefs.compression_enabled,
        chunk_size=prefs.chunk_size or settings.chunk_size,
        chunk_overlap=prefs.chunk_overlap if prefs.chunk_overlap is not None else settings.chunk_overlap,
    )
