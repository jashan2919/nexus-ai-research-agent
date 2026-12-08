"""Retrieval orchestration: semantic, keyword (BM25) and hybrid (RRF) search with reranking.

Pipeline (hybrid):
    query ─┬─ embed → Qdrant top-N (owner-scoped) ─┐
           └─ BM25 over owner-scoped chunks ───────┴─ Reciprocal Rank Fusion → rerank → top-k

The relational DB is the source of truth for chunk text and document status; vector
hits are joined back to ``chunks``/``documents`` (again scoped by owner) so deleted or
not-yet-indexed documents can never leak into results.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import SearchMode, Settings
from app.models import Chunk, Document, DocumentStatus
from app.rag.embeddings import Embedder
from app.rag.keyword import KeywordIndexCache
from app.rag.reranker import Reranker
from app.rag.vector_store import VectorStore

logger = logging.getLogger(__name__)


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    document_name: str
    collection_id: str | None
    chunk_index: int
    text: str
    page_start: int
    page_end: int
    char_start: int
    char_end: int
    section: str | None = None
    injection_flag: bool = False
    semantic_score: float | None = None
    keyword_score: float | None = None
    semantic_rank: int | None = None
    keyword_rank: int | None = None
    fused_score: float = 0.0
    rerank_score: float | None = None

    @property
    def score(self) -> float:
        return self.rerank_score if self.rerank_score is not None else self.fused_score

    @property
    def page_label(self) -> str:
        return f"p. {self.page_start}" if self.page_start == self.page_end else f"pp. {self.page_start}–{self.page_end}"

    def to_dict(self, include_text: bool = True) -> dict[str, Any]:
        data = asdict(self)
        data["score"] = round(self.score, 6)
        if not include_text:
            data.pop("text")
        return data


@dataclass
class RetrievalQuery:
    query: str
    owner_id: str
    mode: SearchMode = "hybrid"
    top_k: int = 8
    document_ids: list[str] | None = None
    collection_id: str | None = None
    rerank: bool = True


@dataclass
class RetrievalResult:
    query: str
    mode: str
    chunks: list[RetrievedChunk]
    reranker: str | None
    timings_ms: dict[str, float] = field(default_factory=dict)
    candidate_counts: dict[str, int] = field(default_factory=dict)


class Retriever:
    def __init__(self, settings: Settings, embedder: Embedder, vector_store: VectorStore,
                 keyword_cache: KeywordIndexCache, reranker: Reranker) -> None:
        self.settings = settings
        self.embedder = embedder
        self.vector_store = vector_store
        self.keyword_cache = keyword_cache
        self.reranker = reranker

    # ------------------------------------------------------------------ public
    def search(self, db: Session, q: RetrievalQuery) -> RetrievalResult:
        t0 = time.perf_counter()
        timings: dict[str, float] = {}
        counts: dict[str, int] = {}
        candidate_k = max(self.settings.retrieval_candidate_k, q.top_k)
        if not q.query.strip():
            return RetrievalResult(q.query, q.mode, [], None, {"total": 0.0}, {})

        semantic: list[tuple[str, float]] = []
        keyword: list[tuple[str, float]] = []
        if q.mode in ("semantic", "hybrid"):
            t = time.perf_counter()
            vector = self.embedder.embed_query(q.query)
            timings["embed"] = _ms(t)
            t = time.perf_counter()
            hits = self.vector_store.search(vector, q.owner_id, limit=candidate_k,
                                            document_ids=q.document_ids, collection_id=q.collection_id)
            semantic = [(h.chunk_id, h.score) for h in hits]
            timings["vector_search"] = _ms(t)
            counts["semantic"] = len(semantic)
        if q.mode in ("keyword", "hybrid"):
            t = time.perf_counter()
            keyword = self._keyword_search(db, q, candidate_k)
            timings["keyword_search"] = _ms(t)
            counts["keyword"] = len(keyword)

        fused = self._fuse(q.mode, semantic, keyword)
        chunks = self._hydrate(db, q.owner_id, fused)
        counts["fused"] = len(chunks)

        reranker_name = None
        if q.rerank and chunks:
            t = time.perf_counter()
            chunks = self.reranker.rerank(q.query, chunks)
            timings["rerank"] = _ms(t)
            reranker_name = self.reranker.name
        else:
            chunks.sort(key=lambda c: c.fused_score, reverse=True)
        timings["total"] = _ms(t0)
        logger.info("retrieval_completed", extra={"mode": q.mode, "results": min(len(chunks), q.top_k),
                                                  "candidates": counts, "ms": timings["total"]})
        return RetrievalResult(q.query, q.mode, chunks[: q.top_k], reranker_name, timings, counts)

    def invalidate_keyword_cache(self) -> None:
        self.keyword_cache.clear()

    # ----------------------------------------------------------------- internals
    def _scope_conditions(self, q: RetrievalQuery) -> list[Any]:
        conditions: list[Any] = [Chunk.owner_id == q.owner_id, Document.status == DocumentStatus.INDEXED.value]
        if q.document_ids:
            conditions.append(Chunk.document_id.in_(q.document_ids))
        if q.collection_id:
            conditions.append(Chunk.collection_id == q.collection_id)
        return conditions

    def _keyword_search(self, db: Session, q: RetrievalQuery, limit: int) -> list[tuple[str, float]]:
        conditions = self._scope_conditions(q)
        signature = db.execute(
            select(func.count(Chunk.id), func.max(Chunk.created_at)).join(Document).where(*conditions)
        ).one()
        if not signature[0]:
            return []
        key = (q.owner_id, q.collection_id, tuple(sorted(q.document_ids or [])), signature[0], str(signature[1]))

        def loader() -> list[tuple[str, str]]:
            rows = db.execute(select(Chunk.id, Chunk.text).join(Document).where(*conditions)).all()
            return [(r[0], r[1]) for r in rows]

        index = self.keyword_cache.get_or_build(key, loader)
        return index.search(q.query, limit)

    def _fuse(self, mode: str, semantic: list[tuple[str, float]],
              keyword: list[tuple[str, float]]) -> dict[str, dict[str, float | int | None]]:
        fused: dict[str, dict[str, float | int | None]] = {}
        k = self.settings.rrf_k
        for rank, (cid, score) in enumerate(semantic, start=1):
            entry = fused.setdefault(cid, {"semantic_score": None, "keyword_score": None,
                                           "semantic_rank": None, "keyword_rank": None, "fused": 0.0})
            entry["semantic_score"], entry["semantic_rank"] = round(score, 6), rank
        for rank, (cid, score) in enumerate(keyword, start=1):
            entry = fused.setdefault(cid, {"semantic_score": None, "keyword_score": None,
                                           "semantic_rank": None, "keyword_rank": None, "fused": 0.0})
            entry["keyword_score"], entry["keyword_rank"] = round(score, 6), rank
        for entry in fused.values():
            if mode == "semantic":
                entry["fused"] = float(entry["semantic_score"] or 0.0)
            elif mode == "keyword":
                entry["fused"] = float(entry["keyword_score"] or 0.0)
            else:  # Reciprocal Rank Fusion
                score = 0.0
                if entry["semantic_rank"]:
                    score += self.settings.semantic_weight / (k + int(entry["semantic_rank"]))
                if entry["keyword_rank"]:
                    score += self.settings.keyword_weight / (k + int(entry["keyword_rank"]))
                entry["fused"] = round(score, 8)
        return fused

    def _hydrate(self, db: Session, owner_id: str,
                 fused: dict[str, dict[str, float | int | None]]) -> list[RetrievedChunk]:
        if not fused:
            return []
        rows = db.execute(
            select(Chunk, Document.filename)
            .join(Document)
            .where(Chunk.id.in_(list(fused)), Chunk.owner_id == owner_id,
                   Document.status == DocumentStatus.INDEXED.value)
        ).all()
        out: list[RetrievedChunk] = []
        for chunk, filename in rows:
            meta = fused[chunk.id]
            out.append(RetrievedChunk(
                chunk_id=chunk.id, document_id=chunk.document_id, document_name=filename,
                collection_id=chunk.collection_id, chunk_index=chunk.chunk_index, text=chunk.text,
                page_start=chunk.page_start, page_end=chunk.page_end, char_start=chunk.char_start,
                char_end=chunk.char_end, section=chunk.section, injection_flag=chunk.injection_flag,
                semantic_score=meta["semantic_score"],  # type: ignore[arg-type]
                keyword_score=meta["keyword_score"],  # type: ignore[arg-type]
                semantic_rank=meta["semantic_rank"],  # type: ignore[arg-type]
                keyword_rank=meta["keyword_rank"],  # type: ignore[arg-type]
                fused_score=float(meta["fused"] or 0.0),
            ))
        return out


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
