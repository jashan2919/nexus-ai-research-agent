from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin, UTCDateTime

if TYPE_CHECKING:
    from app.models.collection import Collection


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Temporary public-demo workspaces: deleted with all their data once demo_expires_at has passed.
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False, index=True)
    # UTCDateTime like every other timestamp: SQLite drops tzinfo, and the API then sent a time
    # without an offset, which browsers read as local time.
    demo_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    settings: Mapped[UserSettings | None] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    collections: Mapped[list[Collection]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class UserSettings(Base):
    """Per-user research preferences. Provider credentials are server-side only and never stored here."""

    __tablename__ = "user_settings"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    llm_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    search_mode: Mapped[str] = mapped_column(String(16), default="hybrid", nullable=False)
    top_k: Mapped[int] = mapped_column(Integer, default=8, nullable=False)
    rerank_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    compression_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    chunk_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_overlap: Mapped[int | None] = mapped_column(Integer, nullable=True)

    user: Mapped[User] = relationship(back_populates="settings")
