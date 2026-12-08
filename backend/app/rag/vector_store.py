"""Qdrant vector store with mandatory per-user isolation.

Every search and delete is built through ``_scope_filter`` which *always* adds an
``owner_id`` must-condition; there is no code path that queries without it.

Local mode uses Qdrant's embedded engine (``QdrantClient(path=...)``) so the app runs
without a Qdrant server; production points ``QDRANT_URL`` at a Qdrant service.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

from app.core.config import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VectorRecord:
    chunk_id: str
    vector: list[float]
    payload: dict[str, Any]


@dataclass(frozen=True)
class VectorHit:
    chunk_id: str
    score: float
    payload: dict[str, Any]


class VectorStore:
    def __init__(self, client: QdrantClient, collection_name: str, dimension: int, *, local: bool) -> None:
        self._client = client
        self.collection_name = collection_name
        self.dimension = dimension
        # The embedded engine is not designed for concurrent writers; serialise access to it.
        self._lock = threading.RLock() if local else None
        self._ensure_collection()

    # -- lifecycle -----------------------------------------------------------
    def _locked(self):  # type: ignore[no-untyped-def]
        return self._lock if self._lock is not None else _NullLock()

    def _ensure_collection(self) -> None:
        with self._locked():
            if not self._client.collection_exists(self.collection_name):
                self._client.create_collection(
                    collection_name=self.collection_name,
                    vectors_config=qm.VectorParams(size=self.dimension, distance=qm.Distance.COSINE),
                )
                if self._lock is None:  # payload indexes only exist on a Qdrant server
                    for field in ("owner_id", "document_id", "collection_id"):
                        self._client.create_payload_index(
                            self.collection_name, field_name=field, field_schema=qm.PayloadSchemaType.KEYWORD
                        )
                logger.info("qdrant_collection_created", extra={"collection": self.collection_name})

    def ping(self) -> bool:
        try:
            with self._locked():
                self._client.get_collection(self.collection_name)
            return True
        except Exception:  # noqa: BLE001
            return False

    # -- writes ----------------------------------------------------------------
    def upsert(self, records: list[VectorRecord], batch_size: int = 256) -> None:
        for i in range(0, len(records), batch_size):
            batch = records[i:i + batch_size]
            points = [qm.PointStruct(id=r.chunk_id, vector=r.vector, payload=r.payload) for r in batch]
            with self._locked():
                self._client.upsert(self.collection_name, points=points, wait=True)

    def delete_document(self, owner_id: str, document_id: str) -> None:
        with self._locked():
            self._client.delete(
                self.collection_name,
                points_selector=qm.FilterSelector(filter=_scope_filter(owner_id, document_ids=[document_id])),
                wait=True,
            )

    def set_document_collection(self, owner_id: str, document_id: str, collection_id: str | None) -> None:
        with self._locked():
            self._client.set_payload(
                self.collection_name,
                payload={"collection_id": collection_id},
                points=qm.FilterSelector(filter=_scope_filter(owner_id, document_ids=[document_id])),
                wait=True,
            )

    # -- reads -----------------------------------------------------------------
    def search(
        self,
        query_vector: list[float],
        owner_id: str,
        *,
        limit: int,
        document_ids: list[str] | None = None,
        collection_id: str | None = None,
    ) -> list[VectorHit]:
        with self._locked():
            response = self._client.query_points(
                self.collection_name,
                query=query_vector,
                query_filter=_scope_filter(owner_id, document_ids=document_ids, collection_id=collection_id),
                limit=limit,
                with_payload=True,
            )
        hits = []
        for point in response.points:
            payload = point.payload or {}
            if payload.get("owner_id") != owner_id:  # defence in depth; the filter already guarantees this
                logger.error("cross_tenant_vector_hit_blocked")
                continue
            hits.append(VectorHit(str(point.id), float(point.score), payload))
        return hits

    def count(self, owner_id: str) -> int:
        with self._locked():
            return self._client.count(self.collection_name, count_filter=_scope_filter(owner_id), exact=True).count


class _NullLock:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: object) -> None:
        return None


def _scope_filter(owner_id: str, *, document_ids: list[str] | None = None,
                  collection_id: str | None = None) -> qm.Filter:
    if not owner_id:
        raise ValueError("owner_id is required for every vector-store operation")
    must: list[qm.Condition] = [qm.FieldCondition(key="owner_id", match=qm.MatchValue(value=owner_id))]
    if document_ids:
        must.append(qm.FieldCondition(key="document_id", match=qm.MatchAny(any=list(document_ids))))
    if collection_id:
        must.append(qm.FieldCondition(key="collection_id", match=qm.MatchValue(value=collection_id)))
    return qm.Filter(must=must)


def collection_name_for(prefix: str, embedder_name: str, dimension: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", embedder_name.lower()).strip("_")
    return f"{prefix}_{slug}_{dimension}"[:120]


def build_vector_store(settings: Settings, embedder_name: str, dimension: int,
                       client: QdrantClient | None = None) -> VectorStore:
    local = False
    if client is None:
        if settings.qdrant_url:
            api_key = settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None
            client = QdrantClient(url=settings.qdrant_url, api_key=api_key, timeout=30)
        else:
            assert settings.qdrant_path is not None
            settings.qdrant_path.mkdir(parents=True, exist_ok=True)
            client = QdrantClient(path=str(settings.qdrant_path))
            local = True
    else:
        local = True
    name = collection_name_for(settings.qdrant_collection_prefix, embedder_name, dimension)
    return VectorStore(client, name, dimension, local=local)
