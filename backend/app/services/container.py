"""Process-wide service container.

Built once at API start-up (and once per Celery worker). Tests build their own
container with in-memory backends via ``build_container(settings, qdrant_client=...)``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from qdrant_client import QdrantClient

from app.core.config import Settings
from app.core.rate_limit import InMemoryRateLimiter, RateLimiter, RedisRateLimiter
from app.rag.embeddings import Embedder, build_embedder
from app.rag.keyword import KeywordIndexCache
from app.rag.reranker import Reranker, build_reranker
from app.rag.retriever import Retriever
from app.rag.vector_store import VectorStore, build_vector_store
from app.services.storage import FileStorage

if TYPE_CHECKING:
    from app.services.task_queue import TaskDispatcher

logger = logging.getLogger(__name__)


@dataclass
class Container:
    settings: Settings
    embedder: Embedder
    vector_store: VectorStore
    keyword_cache: KeywordIndexCache
    reranker: Reranker
    retriever: Retriever
    storage: FileStorage
    rate_limiter: RateLimiter
    dispatcher: TaskDispatcher | None = None


_container: Container | None = None


def build_container(settings: Settings, *, qdrant_client: QdrantClient | None = None,
                    with_dispatcher: bool = True) -> Container:
    embedder = build_embedder(settings)
    vector_store = build_vector_store(settings, embedder.name, embedder.dimension, client=qdrant_client)
    keyword_cache = KeywordIndexCache()
    reranker = build_reranker(settings)
    retriever = Retriever(settings, embedder, vector_store, keyword_cache, reranker)
    assert settings.upload_dir is not None
    storage = FileStorage(settings.upload_dir)
    limiter: RateLimiter = (
        RedisRateLimiter(settings.redis_url) if settings.redis_url and settings.app_env != "test"
        else InMemoryRateLimiter()
    )
    container = Container(settings, embedder, vector_store, keyword_cache, reranker, retriever, storage, limiter)
    if with_dispatcher:
        from app.services.task_queue import build_dispatcher

        container.dispatcher = build_dispatcher(container)
    logger.info("container_built", extra={"embedder": embedder.name, "reranker": reranker.name,
                                          "vector_collection": vector_store.collection_name,
                                          "llm_provider": settings.llm_provider,
                                          "task_backend": settings.task_backend})
    return container


def set_container(container: Container | None) -> None:
    global _container
    if _container is not None and _container.dispatcher is not None and container is not _container:
        _container.dispatcher.shutdown()
    _container = container


def get_container() -> Container:
    if _container is None:
        raise RuntimeError("Service container not initialised")
    return _container
