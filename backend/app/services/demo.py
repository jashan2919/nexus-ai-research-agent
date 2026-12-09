"""Temporary public-demo workspaces.

``POST /auth/demo`` creates an ordinary, isolated account flagged ``is_demo`` with an expiry, files
the sample documents into a "Sample documents" collection and queues them through the normal
ingestion pipeline. Nothing about the account is special at query time: it is protected by the same
owner filters as every other account. Expired workspaces are deleted with all their data (database
rows, vectors and stored files) the next time a demo starts and whenever the API starts.
"""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ServiceUnavailableError
from app.core.security import hash_password
from app.database.base import new_id
from app.demo import corpus_files
from app.models import Collection, Document, User, UserSettings
from app.services.container import Container
from app.services.documents import create_document, delete_document, queue_ingestion

logger = logging.getLogger(__name__)


def as_utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; everything here is stored in UTC."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def demo_expired(user: User, now: datetime | None = None) -> bool:
    return bool(user.is_demo and user.demo_expires_at is not None
                and as_utc(user.demo_expires_at) <= (now or datetime.now(UTC)))


def purge_expired_demo_workspaces(db: Session, container: Container, now: datetime | None = None) -> int:
    """Delete every expired demo account with its documents, vectors, files, runs and reports."""
    now = now or datetime.now(UTC)
    expired = [u for u in db.scalars(select(User).where(User.is_demo.is_(True))).all() if demo_expired(u, now)]
    for user in expired:
        for document in db.scalars(select(Document).where(Document.owner_id == user.id)).all():
            delete_document(db, container, document)  # vectors and the stored file, not only the row
        db.delete(user)  # runs, reports, conversations, collections and settings cascade in the database
        db.commit()
    if expired:
        logger.info("demo_workspaces_purged", extra={"count": len(expired)})
    return len(expired)


def start_demo_workspace(db: Session, container: Container) -> User:
    settings = container.settings
    if not settings.demo_enabled:
        raise NotFoundError("The public demo is not enabled on this server")
    purge_expired_demo_workspaces(db, container)
    active = db.scalar(select(func.count()).select_from(User).where(User.is_demo.is_(True))) or 0
    if active >= settings.demo_max_active:
        raise ServiceUnavailableError("All demo workspaces are in use. Please try again later, or create an account.")

    user = User(email=f"demo-{new_id()[:12]}@demo.invalid", full_name="Demo visitor",
                # Nobody knows this password: a demo workspace is reachable only with the token issued here.
                hashed_password=hash_password(secrets.token_urlsafe(32)), is_demo=True,
                demo_expires_at=datetime.now(UTC) + timedelta(minutes=settings.demo_ttl_minutes))
    user.settings = UserSettings()
    db.add(user)
    db.flush()
    collection = Collection(owner_id=user.id, name="Sample documents", color="ochre",
                            description="Synthetic documents loaded for the demo. All names and figures are fictional.")
    db.add(collection)
    db.commit()
    documents = []
    for path in corpus_files():
        with path.open("rb") as stream:
            documents.append(create_document(db, container, owner_id=user.id, stream=stream, filename=path.name,
                                             collection_id=collection.id, prefs=user.settings))
    for document in documents:
        queue_ingestion(container, document.id)
    logger.info("demo_workspace_started", extra={"user_id": user.id, "documents": len(documents)})
    return user
