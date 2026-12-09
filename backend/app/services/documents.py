"""Document lifecycle operations shared by API routes."""

from __future__ import annotations

import logging
from typing import BinaryIO

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.database.base import new_id
from app.models import Chunk, Document, DocumentStatus, UserSettings
from app.services.container import Container

logger = logging.getLogger(__name__)


def effective_chunking(container: Container, prefs: UserSettings | None) -> tuple[int, int]:
    size = (prefs.chunk_size if prefs and prefs.chunk_size else None) or container.settings.chunk_size
    overlap = (prefs.chunk_overlap if prefs and prefs.chunk_overlap is not None else None)
    if overlap is None:
        overlap = container.settings.chunk_overlap
    return size, min(overlap, size // 2)


def create_document(db: Session, container: Container, *, owner_id: str, stream: BinaryIO, filename: str,
                    collection_id: str | None, prefs: UserSettings | None) -> Document:
    document_id = new_id()
    stored = container.storage.save_upload(stream, owner_id=owner_id, document_id=document_id, filename=filename,
                                           max_bytes=container.settings.max_upload_bytes)
    duplicate = db.scalar(select(Document).where(Document.owner_id == owner_id, Document.sha256 == stored.sha256,
                                                 Document.collection_id.is_(collection_id) if collection_id is None
                                                 else Document.collection_id == collection_id))
    if duplicate is not None:
        container.storage.delete(str(stored.path))
        raise ConflictError(f"This file is already in the collection as '{duplicate.filename}'",
                            details={"document_id": duplicate.id})
    size, overlap = effective_chunking(container, prefs)
    document = Document(id=document_id, owner_id=owner_id, collection_id=collection_id, filename=filename,
                        file_type=stored.file_type, content_type=stored.content_type, size_bytes=stored.size_bytes,
                        sha256=stored.sha256, storage_path=str(stored.path), status=DocumentStatus.PENDING.value,
                        chunk_size=size, chunk_overlap=overlap)
    db.add(document)
    db.commit()
    logger.info("document_uploaded", extra={"document_id": document.id, "file_type": stored.file_type,
                                            "size_bytes": stored.size_bytes})
    return document


def queue_ingestion(container: Container, document_id: str) -> bool:
    """Queue a pending document. Returns False, with the document marked failed, if that fails."""
    from app.services.jobs import queue_document

    return queue_document(container, document_id)


def delete_document(db: Session, container: Container, document: Document) -> None:
    container.vector_store.delete_document(document.owner_id, document.id)
    container.storage.delete(document.storage_path)
    db.delete(document)
    db.commit()
    logger.info("document_deleted", extra={"document_id": document.id})


def move_documents(db: Session, container: Container, owner_id: str, document_ids: list[str],
                   collection_id: str | None) -> None:
    """Change collection membership in the DB, the chunk rows and the vector payloads."""
    if not document_ids:
        return
    db.execute(update(Document).where(Document.owner_id == owner_id, Document.id.in_(document_ids))
               .values(collection_id=collection_id))
    db.execute(update(Chunk).where(Chunk.owner_id == owner_id, Chunk.document_id.in_(document_ids))
               .values(collection_id=collection_id))
    for doc_id in document_ids:
        container.vector_store.set_document_collection(owner_id, doc_id, collection_id)
    db.commit()
