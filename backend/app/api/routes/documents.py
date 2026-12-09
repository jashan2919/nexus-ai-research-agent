from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import MAX_QUERY_INT, container_dep, get_current_user, get_owned, rate_limit
from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.database.session import get_db
from app.models import Chunk, Collection, Document, DocumentStatus, User, UserSettings
from app.schemas.api import ChunkOut, DocumentOut, DocumentUpdate
from app.services import documents as doc_service
from app.services.container import Container
from app.services.storage import sanitize_filename

router = APIRouter(prefix="/documents", tags=["documents"])


class DocumentList(BaseModel):
    items: list[DocumentOut]
    total: int


class ChunkList(BaseModel):
    items: list[ChunkOut]
    total: int


def to_out(doc: Document, container: Container) -> DocumentOut:
    out = DocumentOut.model_validate(doc)
    out.reindex_required = (doc.status == DocumentStatus.INDEXED.value
                            and doc.embedding_model != container.embedder.name)
    return out


@router.post("", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED,
             summary="Upload a PDF, DOCX or TXT file and queue it for indexing",
             dependencies=[Depends(rate_limit("upload", "rate_limit_upload_per_minute"))])
def upload_document(
    file: Annotated[UploadFile, File(description="PDF, DOCX or TXT file")],
    collection_id: Annotated[str | None, Form()] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    container: Container = Depends(container_dep),
) -> DocumentOut:
    collection_id = collection_id or None
    if collection_id:
        get_owned(db, Collection, collection_id, user.id, "Collection")
    filename = sanitize_filename(file.filename or "")
    prefs = db.get(UserSettings, user.id)
    document = doc_service.create_document(db, container, owner_id=user.id, stream=file.file, filename=filename,
                                           collection_id=collection_id, prefs=prefs)
    if not doc_service.queue_ingestion(container, document.id):
        db.refresh(document)  # marked failed: the job queue was unavailable
    return to_out(document, container)


@router.get("", response_model=DocumentList, summary="List documents with filtering and pagination")
def list_documents(
    collection_id: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_QUERY_INT)] = 0,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    container: Container = Depends(container_dep),
) -> DocumentList:
    conditions = [Document.owner_id == user.id]
    if collection_id == "none":
        conditions.append(Document.collection_id.is_(None))
    elif collection_id:
        conditions.append(Document.collection_id == collection_id)
    if status_filter:
        conditions.append(Document.status == status_filter)
    if q:
        pattern = f"%{q.lower()}%"
        conditions.append(or_(func.lower(Document.filename).like(pattern), func.lower(Document.title).like(pattern)))
    total = db.scalar(select(func.count(Document.id)).where(*conditions)) or 0
    docs = db.scalars(select(Document).where(*conditions).order_by(Document.created_at.desc(), Document.id.desc())
                      .limit(limit).offset(offset)).all()
    return DocumentList(items=[to_out(d, container) for d in docs], total=total)


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                 container: Container = Depends(container_dep)) -> DocumentOut:
    return to_out(get_owned(db, Document, document_id, user.id, "Document"), container)


@router.patch("/{document_id}", response_model=DocumentOut, summary="Move a document to another collection")
def update_document(document_id: str, body: DocumentUpdate, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db), container: Container = Depends(container_dep)) -> DocumentOut:
    doc = get_owned(db, Document, document_id, user.id, "Document")
    target = body.collection_id or None
    if target:
        get_owned(db, Collection, target, user.id, "Collection")
    doc_service.move_documents(db, container, user.id, [doc.id], target)
    db.refresh(doc)
    return to_out(doc, container)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Delete a document, its chunks, vectors and stored file")
def delete_document(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                    container: Container = Depends(container_dep)) -> Response:
    doc = get_owned(db, Document, document_id, user.id, "Document")
    doc_service.delete_document(db, container, doc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{document_id}/reindex", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED,
             summary="Re-run extraction, chunking and embedding (e.g. after changing the embedding model)")
def reindex_document(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                     container: Container = Depends(container_dep)) -> DocumentOut:
    doc = get_owned(db, Document, document_id, user.id, "Document")
    if doc.status in (DocumentStatus.PENDING.value, DocumentStatus.PROCESSING.value):
        raise ConflictError("Document is already being processed")
    prefs = db.get(UserSettings, user.id)
    doc.chunk_size, doc.chunk_overlap = doc_service.effective_chunking(container, prefs)
    doc.status = DocumentStatus.PENDING.value
    doc.error_message = None
    db.commit()
    if not doc_service.queue_ingestion(container, doc.id):
        db.refresh(doc)  # marked failed: the job queue was unavailable
    return to_out(doc, container)


@router.get("/{document_id}/chunks", response_model=ChunkList, summary="Inspect a document's indexed chunks")
def list_chunks(
    document_id: str,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_QUERY_INT)] = 0,
    page: Annotated[int | None, Query(ge=1, le=MAX_QUERY_INT)] = None,
    flagged_only: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChunkList:
    get_owned(db, Document, document_id, user.id, "Document")
    conditions = [Chunk.document_id == document_id, Chunk.owner_id == user.id]
    if page is not None:
        conditions += [Chunk.page_start <= page, Chunk.page_end >= page]
    if flagged_only:
        conditions.append(Chunk.injection_flag.is_(True))
    total = db.scalar(select(func.count(Chunk.id)).where(*conditions)) or 0
    rows = db.scalars(select(Chunk).where(*conditions).order_by(Chunk.chunk_index).limit(limit).offset(offset)).all()
    return ChunkList(items=[ChunkOut.model_validate(r) for r in rows], total=total)


@router.get("/{document_id}/file", summary="Download the original uploaded file",
            response_class=FileResponse)
def download_file(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                  container: Container = Depends(container_dep)) -> FileResponse:
    doc = get_owned(db, Document, document_id, user.id, "Document")
    try:
        path = container.storage.resolve(doc.storage_path)
    except BadRequestError as exc:
        raise NotFoundError("File not found") from exc
    if not path.exists():
        raise NotFoundError("Stored file is missing")
    return FileResponse(path, media_type=doc.content_type, filename=doc.filename,
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})
