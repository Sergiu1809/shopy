"""Hybrid ranking inside one product, for `search_product_info` (GH-20 N10, A14;
D-005, PATTERN-011, PATTERN-021).

Only that product's `product` and `reviews` chunks are ranked; policy chunks never
are, even when a policy's id equals the product id. Nothing is embedded, so nothing
is paid, when the product is not in the store or has no such chunk. Every value is
a bound parameter (PATTERN-008).
"""

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import Double, and_, cast, func, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.indexing.embeddings import EmbeddingProvider
from app.models import KbChunk, Product
from app.search.embedding import QueryEmbeddingCache, embed_query, normalize_query
from app.search.service import DEPTH, RRF_K, SEARCHED_SOURCES, or_tsquery

DEFAULT_LIMIT = 3


@dataclass(frozen=True)
class InfoChunk:
    id: int
    source_type: str  # product or reviews
    text: str


async def product_info_chunks(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    store_id: int,
    product_id: int,
    question: str,
    provider: EmbeddingProvider,
    env: Mapping[str, str] = os.environ,
    cache: QueryEmbeddingCache | None = None,
    user_id: int | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[InfoChunk]:
    """The product's chunks best first by RRF (k = `RRF_K`), at most `limit`.

    Another store's product, an unknown one or one without chunks gives `[]` with
    no paid call. Raises `CostCapReached`, `SearchConfigError` or `EmbeddingError`
    when the question cannot be embedded.
    """
    async with sessionmaker() as session:
        chunk_ids = list(
            (
                await session.scalars(
                    select(KbChunk.id)
                    .join(
                        Product,
                        and_(
                            Product.id == KbChunk.source_id,
                            Product.store_id == store_id,
                        ),
                    )
                    .where(
                        KbChunk.store_id == store_id,
                        KbChunk.source_type.in_(SEARCHED_SOURCES),
                        KbChunk.source_id == product_id,
                    )
                )
            ).all()
        )
    if not chunk_ids:
        return []

    text = normalize_query(question)
    vector = await embed_query(
        sessionmaker, text, provider=provider, env=env, cache=cache, user_id=user_id
    )
    async with sessionmaker() as session:
        await session.execute(
            select(
                func.set_config("hnsw.ef_search", str(DEPTH), True),
                func.set_config("hnsw.iterative_scan", "strict_order", True),
            )
        )
        return await _ranked(session, chunk_ids, text, vector, limit)


async def _ranked(
    session: AsyncSession,
    chunk_ids: Sequence[int],
    text: str,
    vector: Sequence[float],
    limit: int,
) -> list[InfoChunk]:
    in_scope = KbChunk.id.in_(chunk_ids)

    q = select(or_tsquery(text).label("query")).cte("q")
    rank_cd = func.ts_rank_cd(KbChunk.tsv, q.c.query)
    fts = (
        select(
            KbChunk.id.label("chunk_id"),
            func.row_number().over(order_by=(rank_cd.desc(), KbChunk.id)).label("rank"),
        )
        .select_from(KbChunk)
        .join(q, KbChunk.tsv.op("@@")(q.c.query))
        .where(in_scope)
        .cte("fts")
    )

    distance = KbChunk.embedding.cosine_distance(list(vector))
    vec = (
        select(
            KbChunk.id.label("chunk_id"),
            func.row_number().over(order_by=(distance, KbChunk.id)).label("rank"),
        )
        .where(in_scope)
        .cte("vec")
    )

    arms = union_all(
        select(fts.c.chunk_id, fts.c.rank), select(vec.c.chunk_id, vec.c.rank)
    ).subquery("arms")
    fused = (
        select(
            arms.c.chunk_id,
            func.sum(1.0 / cast(RRF_K + arms.c.rank, Double)).label("score"),
        )
        .group_by(arms.c.chunk_id)
        .subquery("fused")
    )
    result = await session.execute(
        select(KbChunk.id, KbChunk.source_type, KbChunk.text)
        .join(fused, fused.c.chunk_id == KbChunk.id)
        .order_by(fused.c.score.desc(), KbChunk.id)
        .limit(limit)
    )
    return [
        InfoChunk(id=row.id, source_type=row.source_type, text=row.text)
        for row in result
    ]
