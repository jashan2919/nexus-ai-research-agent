"""Document ingestion pipeline: extract → clean → chunk → scan → embed → index.

Runs in a background worker (Celery in production, a thread pool locally). The same
function is used by both, so behaviour is identical across deployments.
"""

from __future__ import annotations

import logging
import time

from sqlalchemy import delete, update

from app.core.errors import DocumentProcessingError
from app.database.base import new_id, utcnow
from app.database.session import session_scope
from app.models import Chunk, Document, DocumentStatus
from app.rag import injection
from app.rag.chunking import chunk_document
from app.rag.cleaning import clean_text
from app.rag.parsing import PageText, extract
from app.rag.vector_store import VectorRecord
from app.services.container import Container

logger = logging.getLogger(__name__)

MAX_CHUNKS_PER_DOCUMENT = 20_000


def process_document(container: Container, document_id: str) -> str:
    """Index one document. Returns the final status. Never raises for document-level errors."""
    with session_scope() as db:
        # Claim the document atomically: a duplicate delivery of the same job (broker redelivery, or a
        # re-queue by the stale-job sweep) finds it no longer pending and does nothing.
        claimed = db.execute(update(Document)
                             .where(Document.id == document_id, Document.status == DocumentStatus.PENDING.value)
                             .values(status=DocumentStatus.PROCESSING.value, error_message=None,
                                     processing_started_at=utcnow())).rowcount
        doc = db.get(Document, document_id)
        if doc is None:
            logger.warning("ingestion_document_missing", extra={"document_id": document_id})
            return "missing"
        if not claimed:
            logger.info("ingestion_skipped", extra={"document_id": document_id, "status": doc.status})
            return doc.status
        owner_id, file_type, storage_path = doc.owner_id, doc.file_type, doc.storage_path
        collection_id, chunk_size, chunk_overlap = doc.collection_id, doc.chunk_size, doc.chunk_overlap

    started = time.perf_counter()
    store = container.vector_store
    try:
        path = container.storage.resolve(storage_path)
        extracted = extract(path, file_type)
        pages = [PageText(p.page_number, clean_text(p.text)) for p in extracted.pages]
        doc_text, spans = chunk_document(pages, chunk_size, chunk_overlap)
        if not spans:
            raise DocumentProcessingError("Document contains no indexable text")
        if len(spans) > MAX_CHUNKS_PER_DOCUMENT:
            raise DocumentProcessingError(f"Document is too large ({len(spans)} chunks)")

        vectors = []
        batch = container.settings.embedding_batch_size
        for i in range(0, len(spans), batch):
            vectors.extend(container.embedder.embed_documents([s.text for s in spans[i:i + batch]]))

        rows: list[Chunk] = []
        records: list[VectorRecord] = []
        flagged = 0
        for span, vector in zip(spans, vectors, strict=True):
            scan = injection.scan(span.text)
            flagged += int(scan.flagged)
            chunk_id = new_id()
            rows.append(Chunk(
                id=chunk_id, document_id=document_id, owner_id=owner_id, collection_id=collection_id,
                chunk_index=span.index, page_start=span.page_start, page_end=span.page_end,
                char_start=span.char_start, char_end=span.char_end, section=span.section, text=span.text,
                token_count=span.token_count, injection_flag=scan.flagged, injection_score=scan.score,
            ))
            records.append(VectorRecord(chunk_id, vector, {
                "owner_id": owner_id, "document_id": document_id, "collection_id": collection_id,
                "chunk_index": span.index, "page_start": span.page_start, "page_end": span.page_end,
            }))

        # Replace any previous index for this document (re-index is idempotent).
        store.delete_document(owner_id, document_id)
        with session_scope() as db:
            db.execute(delete(Chunk).where(Chunk.document_id == document_id))
            db.add_all(rows)
            db.flush()
            store.upsert(records)
            doc = db.get(Document, document_id)
            if doc is None:  # deleted while processing
                raise DocumentProcessingError("Document was deleted during processing")
            elapsed = int((time.perf_counter() - started) * 1000)
            doc.status = DocumentStatus.INDEXED.value
            doc.title = (extracted.title or "")[:300] or None
            doc.page_count = extracted.page_count
            doc.chunk_count = len(rows)
            doc.token_count = sum(r.token_count for r in rows)
            doc.char_count = len(doc_text.text)
            doc.flagged_chunk_count = flagged
            doc.embedding_model = container.embedder.name
            doc.processing_finished_at = utcnow()
            doc.processing_ms = elapsed
        logger.info("document_indexed", extra={"document_id": document_id, "chunks": len(rows),
                                               "pages": extracted.page_count, "flagged_chunks": flagged,
                                               "ms": elapsed})
        return DocumentStatus.INDEXED.value
    except DocumentProcessingError as exc:
        _mark_failed(container, owner_id, document_id, exc.message)
        logger.info("document_rejected", extra={"document_id": document_id, "reason": exc.message})
    except Exception:
        logger.exception("document_processing_error", extra={"document_id": document_id})
        _mark_failed(container, owner_id, document_id, "Internal error while processing the document")
    return DocumentStatus.FAILED.value


def _mark_failed(container: Container, owner_id: str, document_id: str, message: str) -> None:
    try:
        container.vector_store.delete_document(owner_id, document_id)
    except Exception:  # noqa: BLE001
        logger.warning("vector_cleanup_failed", extra={"document_id": document_id})
    with session_scope() as db:
        db.execute(delete(Chunk).where(Chunk.document_id == document_id))
        doc = db.get(Document, document_id)
        if doc is not None:
            doc.status = DocumentStatus.FAILED.value
            doc.error_message = message[:1000]
            doc.chunk_count = 0
            doc.processing_finished_at = utcnow()
