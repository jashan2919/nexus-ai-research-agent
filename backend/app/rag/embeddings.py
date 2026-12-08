"""Embedding providers.

* ``hash``      – deterministic feature-hashing embedder (no model download, no API key).
                  A *lexical* vector space: strong on term overlap, weak on paraphrase.
                  Used for offline demo mode and fast tests; clearly labelled in the UI.
* ``fastembed`` – local ONNX sentence embeddings (default BAAI/bge-small-en-v1.5, 384-d).
                  Real semantic embeddings, CPU only, model downloaded on first use.
* ``openai``    – OpenAI embeddings API (default text-embedding-3-small, 1536-d).
"""

from __future__ import annotations

import hashlib
import itertools
import logging
import math
import threading
from typing import Protocol

import numpy as np

from app.core.config import Settings
from app.rag.text import content_terms

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    name: str
    dimension: int
    is_semantic: bool

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def _normalise(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


class HashingEmbedder:
    """Signed feature hashing over stemmed unigrams, bigrams and character trigrams,
    with sub-linear term-frequency weighting and L2 normalisation."""

    is_semantic = False

    def __init__(self, dimension: int = 768) -> None:
        self.dimension = dimension
        self.name = f"hash-v1-{dimension}"

    def _features(self, text: str) -> dict[str, float]:
        terms = content_terms(text)
        feats: dict[str, float] = {}
        for t in terms:
            feats[f"u:{t}"] = feats.get(f"u:{t}", 0.0) + 1.0
        for a, b in itertools.pairwise(terms):
            key = f"b:{a}_{b}"
            feats[key] = feats.get(key, 0.0) + 0.7
        for t in terms:
            padded = f"#{t}#"
            if len(padded) > 4:
                for i in range(len(padded) - 2):
                    key = f"c:{padded[i:i + 3]}"
                    feats[key] = feats.get(key, 0.0) + 0.15
        return feats

    def _embed(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dimension, dtype=np.float32)
        for feature, weight in self._features(text).items():
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            value = int.from_bytes(digest, "little")
            index = value % self.dimension
            sign = 1.0 if (value >> 63) & 1 else -1.0
            vec[index] += sign * (1.0 + math.log(weight)) if weight >= 1 else sign * weight
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return _normalise(np.vstack([self._embed(t) for t in texts])).tolist()

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class FastEmbedEmbedder:
    is_semantic = True

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5", batch_size: int = 64) -> None:
        from fastembed import TextEmbedding  # optional dependency

        self._model = TextEmbedding(model_name=model_name)
        self._lock = threading.Lock()  # onnxruntime sessions are not guaranteed re-entrant
        self._batch_size = batch_size
        probe = next(iter(self._model.embed(["dimension probe"])))
        self.dimension = len(probe)
        self.name = f"fastembed:{model_name}"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        with self._lock:
            vectors = list(self._model.passage_embed(texts, batch_size=self._batch_size))
        return _normalise(np.vstack(vectors)).tolist()

    def embed_query(self, text: str) -> list[float]:
        with self._lock:
            vector = next(iter(self._model.query_embed([text])))
        return _normalise(np.asarray([vector]))[0].tolist()


class OpenAIEmbedder:
    is_semantic = True

    def __init__(self, api_key: str, model_name: str = "text-embedding-3-small", batch_size: int = 128,
                 timeout: float = 60.0) -> None:
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key, timeout=timeout, max_retries=3)
        self._model_name = model_name
        self._batch_size = min(batch_size, 2048)
        self.dimension = {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072,
                          "text-embedding-ada-002": 1536}.get(model_name, 0)
        if not self.dimension:
            self.dimension = len(self._embed_batch(["dimension probe"])[0])
        self.name = f"openai:{model_name}"

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        response = self._client.embeddings.create(model=self._model_name, input=texts)
        return [item.embedding for item in sorted(response.data, key=lambda d: d.index)]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self._batch_size):
            out.extend(self._embed_batch([t.replace("\n", " ") for t in texts[i:i + self._batch_size]]))
        return out

    def embed_query(self, text: str) -> list[float]:
        return self._embed_batch([text.replace("\n", " ")])[0]


def build_embedder(settings: Settings) -> Embedder:
    provider = settings.embedding_provider
    if provider == "fastembed":
        return FastEmbedEmbedder(settings.embedding_model or "BAAI/bge-small-en-v1.5", settings.embedding_batch_size)
    if provider == "openai":
        if not settings.openai_api_key:
            raise ValueError("EMBEDDING_PROVIDER=openai requires OPENAI_API_KEY")
        return OpenAIEmbedder(settings.openai_api_key.get_secret_value(),
                              settings.embedding_model or "text-embedding-3-small", settings.embedding_batch_size)
    return HashingEmbedder(settings.embedding_dimension)


def cosine(a: list[float], b: list[float]) -> float:
    va, vb = np.asarray(a), np.asarray(b)
    denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
    return float(va @ vb / denom) if denom else 0.0
