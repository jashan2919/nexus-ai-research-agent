"""Evidence from different searches is ranked on one 0-1 scale, with reranking on or off."""

from __future__ import annotations

import contextlib
from types import SimpleNamespace

import pytest

from app.agents.evidence import EvidencePool, relevance
from app.agents.reasoning import DocInfo
from app.rag.retriever import RetrievalResult, RetrievedChunk
from app.tools import search_tools
from app.tools.base import ToolContext
from app.tools.search_tools import DocumentSearchTool, KeywordSearchTool, SearchInput


def _chunk(cid: str, doc: str, fused: float, rerank: float | None = None) -> RetrievedChunk:
    text = f"Passage {cid} about battery storage capacity in megawatt hours."
    return RetrievedChunk(chunk_id=cid, document_id=doc, document_name=f"{doc}.txt", collection_id=None,
                          chunk_index=0, text=text, page_start=1, page_end=1, char_start=0, char_end=len(text),
                          fused_score=fused, rerank_score=rerank)


def test_unreranked_scores_are_scaled_per_result_set() -> None:
    keyword = relevance([_chunk("k1", "A", 1.27), _chunk("k2", "A", 0.635)])
    hybrid = relevance([_chunk("h1", "A", 0.0325), _chunk("h2", "B", 0.026)])
    semantic = relevance([_chunk("s1", "A", 0.3), _chunk("s2", "B", -0.1)])
    assert keyword == {"k1": 1.0, "k2": 0.5}
    assert hybrid == pytest.approx({"h1": 1.0, "h2": 0.8})
    assert semantic == {"s1": 1.0, "s2": 0.0}  # a negative cosine is not negative relevance


def test_reranked_scores_are_kept() -> None:
    assert relevance([_chunk("r1", "A", 0.03, rerank=0.82), _chunk("r2", "B", 0.02, rerank=0.41)]) == {
        "r1": 0.82, "r2": 0.41}


def test_keyword_follow_up_does_not_bury_hybrid_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    results = {
        "hybrid": [_chunk("h1", "A", 0.0325), _chunk("h2", "B", 0.026)],  # RRF scale
        "keyword": [_chunk("k1", "A", 1.27)],  # BM25 scale
    }

    class _Retriever:
        def search(self, _db, query):  # type: ignore[no-untyped-def]
            return RetrievalResult(query=query.query, mode=query.mode, chunks=list(results[query.mode]),
                                   reranker=None)

    monkeypatch.setattr(search_tools, "session_factory", lambda: contextlib.nullcontext)
    container = SimpleNamespace(retriever=_Retriever(), settings=SimpleNamespace(context_token_budget=3500))
    ctx = ToolContext(owner_id="u1", container=container, engine=None, pool=EvidencePool(),  # type: ignore[arg-type]
                      documents={d: DocInfo(d, f"{d}.txt", None, 1) for d in "AB"}, rerank=False)
    DocumentSearchTool().run(SearchInput(query="battery storage"), ctx)
    KeywordSearchTool().run(SearchInput(query="battery storage"), ctx)

    best: dict[str, float] = {}
    for item in ctx.pool.items():
        best[item.chunk.document_id] = max(best.get(item.chunk.document_id, 0.0), item.score)
    # Before: document B scored 0.026 against A's 1.27, so a comparison dropped B (below 0.6 x the top).
    assert best["B"] >= 0.6 * best["A"]
    # And the hybrid search's best passage ranks level with the keyword hit, not behind it.
    order = [i.chunk.chunk_id for i in ctx.pool.select(3500)]
    assert order.index("h1") < order.index("h2")
    assert all(0.0 <= i.score <= 1.0 for i in ctx.pool.items())
