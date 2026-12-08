"""Second-stage reranking of hybrid retrieval candidates.

* ``HeuristicReranker`` – fast, deterministic feature blend (fusion rank, query-term
  coverage, phrase/bigram matches, semantic similarity). No model required.
* ``CrossEncoderReranker`` – a local ONNX cross-encoder (ms-marco MiniLM) via
  fastembed, scoring (query, passage) pairs jointly. Higher quality, more CPU.
"""

from __future__ import annotations

import itertools
import logging
import math
import threading
from typing import TYPE_CHECKING, Protocol

from app.core.config import Settings
from app.rag.text import content_terms

if TYPE_CHECKING:
    from app.rag.retriever import RetrievedChunk

logger = logging.getLogger(__name__)


class Reranker(Protocol):
    name: str

    def rerank(self, query: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]: ...


def _bigrams(terms: list[str]) -> set[tuple[str, str]]:
    return set(itertools.pairwise(terms))


class HeuristicReranker:
    name = "heuristic"
    WEIGHTS = {"fusion": 0.35, "coverage": 0.35, "phrase": 0.15, "semantic": 0.15}

    def rerank(self, query: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
        if not chunks:
            return chunks
        q_terms = content_terms(query)
        q_set, q_bi = set(q_terms), _bigrams(q_terms)
        max_fused = max(c.fused_score for c in chunks) or 1.0
        sem_scores = [c.semantic_score for c in chunks if c.semantic_score is not None]
        sem_min, sem_max = (min(sem_scores), max(sem_scores)) if sem_scores else (0.0, 1.0)
        for c in chunks:
            terms = content_terms(c.text)
            coverage = len(q_set & set(terms)) / len(q_set) if q_set else 0.0
            phrase = len(q_bi & _bigrams(terms)) / len(q_bi) if q_bi else 0.0
            semantic = 0.0
            if c.semantic_score is not None and sem_max > sem_min:
                semantic = (c.semantic_score - sem_min) / (sem_max - sem_min)
            elif c.semantic_score is not None:
                semantic = 1.0
            w = self.WEIGHTS
            c.rerank_score = round(
                w["fusion"] * (c.fused_score / max_fused) + w["coverage"] * coverage
                + w["phrase"] * phrase + w["semantic"] * semantic,
                6,
            )
        return sorted(chunks, key=lambda c: c.rerank_score or 0.0, reverse=True)


class CrossEncoderReranker:
    name = "cross-encoder"

    def __init__(self, model_name: str) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._model = TextCrossEncoder(model_name=model_name)
        self._lock = threading.Lock()
        self.name = f"cross-encoder:{model_name}"

    def rerank(self, query: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
        if not chunks:
            return chunks
        with self._lock:
            scores = list(self._model.rerank(query, [c.text for c in chunks]))
        for c, s in zip(chunks, scores, strict=True):
            c.rerank_score = round(1 / (1 + math.exp(-float(s))), 6)
        return sorted(chunks, key=lambda c: c.rerank_score or 0.0, reverse=True)


class NoopReranker:
    name = "none"

    def rerank(self, query: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
        return chunks


def build_reranker(settings: Settings) -> Reranker:
    if settings.reranker == "cross-encoder":
        try:
            return CrossEncoderReranker(settings.cross_encoder_model)
        except Exception as exc:  # noqa: BLE001 - degrade gracefully, but say so
            logger.warning("cross_encoder_unavailable_falling_back", extra={"error_type": type(exc).__name__})
            return HeuristicReranker()
    if settings.reranker == "none":
        return NoopReranker()
    return HeuristicReranker()
