"""Hybrid search for the P3 tools (GH-14): `hybrid_search(sessionmaker, SearchQuery)`.

No REST route (N8). The caller builds the embedding provider and, per assistant
session, one `QueryEmbeddingCache` (D-018).
"""

from app.indexing.embeddings import EmbeddingError
from app.search.embedding import QueryEmbeddingCache, SearchConfigError
from app.search.schemas import ProductHit, SearchQuery
from app.search.service import hybrid_search
from app.usage.ledger import CostCapReached

__all__ = [
    "CostCapReached",
    "EmbeddingError",
    "ProductHit",
    "QueryEmbeddingCache",
    "SearchConfigError",
    "SearchQuery",
    "hybrid_search",
]
