"""Retrieval tools: DocumentSearchTool (hybrid), SemanticSearchTool and KeywordSearchTool."""

from __future__ import annotations

import logging
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from app.agents.evidence import relevance
from app.core.config import SearchMode
from app.database.session import session_factory
from app.rag.compression import compress
from app.rag.retriever import RetrievalQuery
from app.rag.text import truncate
from app.tools.base import Tool, ToolContext, TransientToolError

logger = logging.getLogger(__name__)


class SearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="Search query")
    top_k: int | None = Field(default=None, ge=1, le=25, description="Number of results (default from settings)")
    document_ids: list[str] = Field(default_factory=list, max_length=50,
                                    description="Restrict to these documents; empty = whole research scope")


class SearchHit(BaseModel):
    ref: int
    chunk_id: str
    document_id: str
    document_name: str
    page_start: int
    page_end: int
    section: str | None
    score: float
    semantic_score: float | None
    keyword_score: float | None
    snippet: str
    injection_flag: bool


class SearchOutput(BaseModel):
    query: str
    mode: str
    reranker: str | None
    hits: list[SearchHit]
    timings_ms: dict[str, float]
    candidate_counts: dict[str, int]
    compression_ratio: float
    dropped_for_budget: int


class _BaseSearchTool(Tool[SearchInput, SearchOutput]):
    mode: ClassVar[SearchMode]
    input_model = SearchInput
    output_model = SearchOutput
    phase = "retrieval"

    def run(self, args: SearchInput, ctx: ToolContext) -> SearchOutput:
        doc_ids = ctx.resolve_documents(args.document_ids)
        query = RetrievalQuery(query=args.query, owner_id=ctx.owner_id, mode=self.mode,
                               top_k=args.top_k or ctx.top_k, document_ids=doc_ids,
                               collection_id=ctx.collection_id, rerank=ctx.rerank)
        try:
            with session_factory()() as db:
                result = ctx.container.retriever.search(db, query)
        except ConnectionError as exc:  # vector DB / database temporarily unreachable
            raise TransientToolError(f"Search backend unavailable: {type(exc).__name__}") from exc
        budget = max(400, ctx.container.settings.context_token_budget // 2)
        compressed = compress(args.query, result.chunks, budget, enabled=ctx.compress)
        hits: list[SearchHit] = []
        scale = relevance(result.chunks)
        for ev in compressed.evidence:
            item = ctx.pool.add(ev.chunk, ev.text, ctx.current_subtask, args.query, scale[ev.chunk.chunk_id])
            c = ev.chunk
            hits.append(SearchHit(ref=item.ref, chunk_id=c.chunk_id, document_id=c.document_id,
                                  document_name=c.document_name, page_start=c.page_start, page_end=c.page_end,
                                  section=c.section, score=round(c.score, 5), semantic_score=c.semantic_score,
                                  keyword_score=c.keyword_score, snippet=truncate(ev.text, 280),
                                  injection_flag=c.injection_flag))
        return SearchOutput(query=args.query, mode=self.mode, reranker=result.reranker, hits=hits,
                            timings_ms=result.timings_ms, candidate_counts=result.candidate_counts,
                            compression_ratio=compressed.ratio, dropped_for_budget=compressed.dropped_chunks)

    def summarize(self, output: SearchOutput) -> dict[str, Any]:
        return {
            "results": len(output.hits),
            "mode": output.mode,
            "reranker": output.reranker,
            "timings_ms": output.timings_ms,
            "candidates": output.candidate_counts,
            "compression_ratio": output.compression_ratio,
            "top_hits": [{"ref": h.ref, "document": h.document_name, "pages": f"{h.page_start}-{h.page_end}",
                          "score": h.score, "snippet": truncate(h.snippet, 180), "chunk_id": h.chunk_id,
                          "document_id": h.document_id}
                         for h in output.hits[:5]],
        }


class DocumentSearchTool(_BaseSearchTool):
    name = "document_search"
    description = ("Hybrid retrieval: semantic vector search + BM25 keyword search fused with Reciprocal Rank "
                   "Fusion, then reranked and context-compressed. The default evidence-gathering tool.")
    mode = "hybrid"


class SemanticSearchTool(_BaseSearchTool):
    name = "semantic_search"
    description = "Dense-embedding similarity search. Best for conceptual or paraphrased information needs."
    mode = "semantic"


class KeywordSearchTool(_BaseSearchTool):
    name = "keyword_search"
    description = "BM25 keyword search. Best for exact names, acronyms, codes and specific figures."
    mode = "keyword"
