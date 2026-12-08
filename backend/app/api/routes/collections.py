from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import container_dep, get_current_user, get_owned
from app.core.errors import ConflictError
from app.database.session import get_db
from app.models import Collection, Document, DocumentStatus, User
from app.schemas.api import CollectionCreate, CollectionOut, CollectionUpdate
from app.services.container import Container
from app.services.documents import move_documents

router = APIRouter(prefix="/collections", tags=["collections"])


def _with_counts(db: Session, owner_id: str, collections: list[Collection]) -> list[CollectionOut]:
    counts = dict(
        (row[0], (row[1], row[2]))
        for row in db.execute(
            select(Document.collection_id, func.count(Document.id),
                   func.sum(case((Document.status == DocumentStatus.INDEXED.value, 1), else_=0)))
            .where(Document.owner_id == owner_id).group_by(Document.collection_id)
        ).all()
    )
    out = []
    for c in collections:
        total, indexed = counts.get(c.id, (0, 0))
        item = CollectionOut.model_validate(c)
        item.document_count, item.indexed_count = int(total or 0), int(indexed or 0)
        out.append(item)
    return out


@router.get("", response_model=list[CollectionOut], summary="List collections with document counts")
def list_collections(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[CollectionOut]:
    items = db.scalars(select(Collection).where(Collection.owner_id == user.id).order_by(Collection.name)).all()
    return _with_counts(db, user.id, list(items))


@router.post("", response_model=CollectionOut, status_code=status.HTTP_201_CREATED)
def create_collection(body: CollectionCreate, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)) -> CollectionOut:
    collection = Collection(owner_id=user.id, name=body.name, description=body.description, color=body.color)
    db.add(collection)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A collection with this name already exists") from exc
    return _with_counts(db, user.id, [collection])[0]


@router.patch("/{collection_id}", response_model=CollectionOut)
def update_collection(collection_id: str, body: CollectionUpdate, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)) -> CollectionOut:
    collection = get_owned(db, Collection, collection_id, user.id, "Collection")
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(collection, field, " ".join(value.split()) if field == "name" else value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A collection with this name already exists") from exc
    return _with_counts(db, user.id, [collection])[0]


@router.delete("/{collection_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Delete a collection (its documents are kept and become unassigned)")
def delete_collection(collection_id: str, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db), container: Container = Depends(container_dep)) -> Response:
    collection = get_owned(db, Collection, collection_id, user.id, "Collection")
    doc_ids = list(db.scalars(select(Document.id).where(Document.owner_id == user.id,
                                                        Document.collection_id == collection_id)))
    move_documents(db, container, user.id, doc_ids, None)
    db.delete(collection)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
