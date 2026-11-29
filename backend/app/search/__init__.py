"""Hybrid search for the P3 tools (GH-14): `hybrid_search(sessionmaker, SearchQuery)`;
inside one product, `product_info_chunks` (GH-20).

No REST route (N8). The caller builds the embedding provider and, per assistant
session, one `QueryEmbeddingCache` (D-018).
"""

from app.indexing.embeddings import EmbeddingError
from app.search.embedding import QueryEmbeddingCache, SearchConfigError
from app.search.product_info import InfoChunk, product_info_chunks
from app.search.schemas import ProductHit, SearchQuery
from app.search.service import hybrid_search, or_tsquery
from app.usage.ledger import CostCapReached

__all__ = [
    "CostCapReached",
    "EmbeddingError",
    "InfoChunk",
    "ProductHit",
    "QueryEmbeddingCache",
    "SearchConfigError",
    "SearchQuery",
    "hybrid_search",
    "or_tsquery",
    "product_info_chunks",
]
