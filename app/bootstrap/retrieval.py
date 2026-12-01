"""Retrieval wiring: the product catalogue and the configured retrieval strategy."""

import logging
from functools import lru_cache
from pathlib import Path

from app.bootstrap.llm import build_embedder
from app.bootstrap.storage import _session_factory
from app.core.config import Settings, get_settings
from app.domain.errors import ConfigurationError
from app.domain.retrieval.base import Retriever
from app.domain.retrieval.keyword import KeywordSearch
from app.domain.retrieval.retrievers import (
    FallbackRetriever,
    HybridRetriever,
    KeywordRetriever,
    VectorRetriever,
)
from app.infra.catalog.json_repository import JsonProductRepository
from app.infra.db.pgvector_index import PgVectorIndex

logger = logging.getLogger(__name__)


@lru_cache
def _products() -> JsonProductRepository:
    return JsonProductRepository(Path(get_settings().products_path))


def build_retriever(settings: Settings, keyword: KeywordSearch) -> Retriever:
    """The configured retrieval strategy. Semantic strategies fall back to keyword search when unavailable."""
    baseline = KeywordRetriever(keyword)
    if settings.retriever == "keyword" or settings.load_test_mode:  # no embeddings in a load test
        return baseline
    if settings.retriever not in ("vector", "hybrid"):
        raise ConfigurationError(f"Unknown RETRIEVER {settings.retriever!r}: use keyword, vector or hybrid")
    if not settings.openai_api_key:
        logger.warning(
            "RETRIEVER=%s needs an OpenAI key for embeddings; using keyword search", settings.retriever
        )
        return baseline
    embedder = build_embedder(settings)
    index = PgVectorIndex(_session_factory())
    if settings.retriever == "vector":
        return FallbackRetriever(VectorRetriever(embedder, index, _products()), baseline)
    return FallbackRetriever(HybridRetriever(embedder, index, _products(), keyword), baseline)
