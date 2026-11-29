"""Rows and vectors for the GH-14 search tests, committed on `indexing_db`.

Chunks are inserted directly (`insert_chunks`) with chosen embeddings, so a test
decides each chunk's vector rank; `ranked_vectors` gives vectors whose cosine
distance to a query vector grows strictly with their position. Test 21 indexes
through the real worker instead (`index_all`). `tsv` is never written: from 0003 it
is generated from `text`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Category, KbChunk, Product, ProductVariant
from tests.indexing_data import ENV, Shop
from tests.stubs import StubEmbeddingProvider, stub_vector
from worker.process import IndexingConfig, Outcome, process_next

Sessionmaker = async_sessionmaker[AsyncSession]


@dataclass(frozen=True)
class Chunk:
    """One chunk to insert; `source_id` is a product id for product and reviews."""

    source_id: int
    text: str
    embedding: Sequence[float]
    source_type: str = "product"
    chunk_index: int = 0


def ranked_vectors(query: Sequence[float], n: int) -> list[list[float]]:
    """n unit vectors; the i-th is the (i+1)-th nearest to `query` by cosine distance.

    Each lies in the plane of `query` and one direction orthogonal to it, at an angle
    from 0.05 to 2.55 rad, so the distances are distinct far above float4 rounding.
    """
    norm = math.sqrt(sum(x * x for x in query))
    q = [x / norm for x in query]
    # Gram-Schmidt on the first basis vector.
    u = [-q[0] * x for x in q]
    u[0] += 1.0
    u_norm = math.sqrt(sum(x * x for x in u))
    u = [x / u_norm for x in u]
    step = 2.5 / max(n, 1)
    vectors = []
    for i in range(n):
        angle = 0.05 + i * step
        c, s = math.cos(angle), math.sin(angle)
        vectors.append([c * a + s * b for a, b in zip(q, u, strict=True)])
    return vectors


def query_vector(text: str) -> list[float]:
    """The stub's vector of a query (no alias)."""
    return stub_vector(text)


async def make_category(sm: Sessionmaker, store_id: int, slug: str, name: str) -> int:
    async with sm() as session, session.begin():
        result = await session.execute(
            insert(Category)
            .values(store_id=store_id, slug=slug, name=name)
            .returning(Category.id)
        )
        return int(result.scalar_one())


async def add_products(
    sm: Sessionmaker,
    shop: Shop,
    stocks: Sequence[int],
    *,
    price_minor: int = 5000,
    prefix: str = "P",
) -> list[int]:
    """One product per stock, each with one variant of that stock; ids in order."""
    async with sm() as session, session.begin():
        result = await session.execute(
            insert(Product).returning(Product.id, sort_by_parameter_order=True),
            [
                {
                    "store_id": shop.store_id,
                    "category_id": shop.category_id,
                    "brand": "Marca",
                    "name": f"Produs {i}",
                    "description": "Fără descriere.",
                    "attributes": {},
                }
                for i in range(len(stocks))
            ],
        )
        ids = [int(row[0]) for row in result.all()]
        await session.execute(
            insert(ProductVariant),
            [
                {
                    "product_id": product_id,
                    "sku": f"{prefix}-{product_id}",
                    "attributes": {},
                    "price_minor": price_minor,
                    "stock": stock,
                }
                for product_id, stock in zip(ids, stocks, strict=True)
            ],
        )
    return ids


async def insert_chunks(
    sm: Sessionmaker, store_id: int, chunks: Sequence[Chunk]
) -> list[int]:
    """Insert the chunks in order, in one transaction; their ids in the same order."""
    async with sm() as session, session.begin():
        result = await session.execute(
            insert(KbChunk).returning(KbChunk.id, sort_by_parameter_order=True),
            [
                {
                    "store_id": store_id,
                    "source_type": chunk.source_type,
                    "source_id": chunk.source_id,
                    "chunk_index": chunk.chunk_index,
                    "text": chunk.text,
                    "embedding": list(chunk.embedding),
                    "source_version": 1 if chunk.source_type != "reviews" else None,
                    "content_hash": f"hash-{chunk.source_type}-{chunk.source_id}",
                }
                for chunk in chunks
            ],
        )
        return [int(row[0]) for row in result.all()]


async def index_all(sm: Sessionmaker, stub: StubEmbeddingProvider) -> None:
    """Run the worker until the outbox is drained; every row must be DONE."""
    config = IndexingConfig.from_env(ENV)
    outcomes: list[Outcome] = []
    for _ in range(100):
        outcome = await process_next(sm, stub, config)
        outcomes.append(outcome)
        if outcome is Outcome.IDLE:
            assert set(outcomes[:-1]) <= {Outcome.DONE}, outcomes
            return
    raise AssertionError(f"the outbox never drained: {outcomes[-5:]}")


def ids(hits: Sequence[Any]) -> list[int]:
    return [hit.product_id for hit in hits]
