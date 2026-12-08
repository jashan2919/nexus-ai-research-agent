from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import container_dep, get_current_user, get_owned, rate_limit
from app.core.errors import BadRequestError
from app.database.session import get_db
from app.models import Collection, Document, User
from app.rag.retriever import RetrievalQuery
from app.schemas.api import SearchRequest, SearchResponse, SearchResultOut
from app.services.container import Container

router = APIRouter(prefix="/search", tags=["search"])


def validate_document_ids(db: Session, owner_id: str, document_ids: list[str]) -> list[str]:
    if not document_ids:
        return []
    unique = list(dict.fromkeys(document_ids))
    owned = set(db.scalars(select(Document.id).where(Document.owner_id == owner_id, Document.id.in_(unique))))
    unknown = [d for d in unique if d not in owned]
    if unknown:
        raise BadRequestError("Some documents were not found", details={"document_ids": unknown})
    return unique


@router.post("", response_model=SearchResponse, summary="Semantic, keyword or hybrid search over your documents",
             dependencies=[Depends(rate_limit("search", "rate_limit_default_per_minute"))])
def search(body: SearchRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db),
           container: Container = Depends(container_dep)) -> SearchResponse:
    if body.collection_id:
        get_owned(db, Collection, body.collection_id, user.id, "Collection")
    doc_ids = validate_document_ids(db, user.id, body.document_ids)
    result = container.retriever.search(db, RetrievalQuery(
        query=body.query, owner_id=user.id, mode=body.mode, top_k=body.top_k, document_ids=doc_ids or None,
        collection_id=body.collection_id, rerank=body.rerank))
    return SearchResponse(
        query=result.query, mode=result.mode, reranker=result.reranker,
        results=[SearchResultOut(**{k: v for k, v in c.to_dict().items() if k in SearchResultOut.model_fields})
                 for c in result.chunks],
        timings_ms=result.timings_ms, candidate_counts=result.candidate_counts,
        embedding_model=container.embedder.name)
