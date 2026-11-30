"""Hybrid search over the index (GH-14; brief §11; D-004, D-005, D-006, D-010).

One read transaction: the full-text arm and the vector arm each take their top
`DEPTH` chunks of the store's product and reviews chunks, unfiltered; reciprocal
rank fusion (k = `RRF_K`) scores each chunk; then the SQL filters; then grouping by
product in Python. Price and stock are read live from product_variants. Every value
is a bound parameter (PATTERN-008).
"""

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Double,
    Text,
    and_,
    cast,
    exists,
    func,
    literal,
    or_,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import REGCONFIG, TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.indexing.embeddings import EmbeddingProvider
from app.models import Category, KbChunk, Product, ProductVariant
from app.search.embedding import QueryEmbeddingCache, embed_query, normalize_query
from app.search.schemas import ChunkHit, ProductHit, SearchQuery, VariantHit

DEPTH = 100  # chunks per arm, before any filter (B1)
RRF_K = 60  # D-005
TS_CONFIG = "romanian_unaccent"  # migration 0003
# Policy chunks belong to get_policy (P3), not to product search (N1).
SEARCHED_SOURCES = ("product", "reviews")


@dataclass(frozen=True)
class _Candidate:
    product_id: int
    chunk: ChunkHit
    score: float


async def hybrid_search(
    sessionmaker: async_sessionmaker[AsyncSession],
    query: SearchQuery,
    *,
    provider: EmbeddingProvider,
    env: Mapping[str, str] = os.environ,
    cache: QueryEmbeddingCache | None = None,
    user_id: int | None = None,
) -> list[ProductHit]:
    """Products matching the query, best first, at most `query.limit`.

    Raises `CostCapReached`, `SearchConfigError` or `EmbeddingError` when the query
    cannot be embedded; there is no full-text-only fallback (B4).
    """
    text = normalize_query(query.query)
    vector = await embed_query(
        sessionmaker, text, provider=provider, env=env, cache=cache, user_id=user_id
    )
    async with sessionmaker() as session:
        # One snapshot: the filters and the returned variants agree (A10).
        await session.connection(
            execution_options={"isolation_level": "REPEATABLE READ"}
        )
        # SET LOCAL with bound values: the HNSW scan reaches the depth even when
        # out-of-scope rows are skipped (A3).
        await session.execute(
            select(
                func.set_config("hnsw.ef_search", str(DEPTH), True),
                func.set_config("hnsw.iterative_scan", "strict_order", True),
            )
        )
        candidates = await _candidates(session, query, text, vector)
        chosen = _group(candidates, query.limit)
        if not chosen:
            return []
        return await _details(session, query, chosen)


def or_tsquery(text: str) -> ColumnElement[Any]:
    """The text's lexemes OR-ed, as a `romanian_unaccent` tsquery (N3, A9).

    plainto_tsquery quotes every lexeme, so only its `&` operators are replaced.
    No lexeme gives an empty query, which matches nothing. `text` is bound.
    """
    plain = func.plainto_tsquery(cast(literal(TS_CONFIG), REGCONFIG), literal(text))
    return cast(func.replace(cast(plain, Text), " & ", " | "), TSQUERY)


def _variant_match(query: SearchQuery) -> list[ColumnElement[bool]]:
    """One variant meets every variant-level condition together (B6).

    An attribute filter is met by the product's attributes or by that variant's,
    as an equal JSON value or a list containing it (B2).
    """
    conditions: list[ColumnElement[bool]] = []
    if query.max_price_minor is not None:
        conditions.append(ProductVariant.price_minor <= query.max_price_minor)
    if query.in_stock_only:
        conditions.append(ProductVariant.stock > 0)
    for key, value in query.attributes.items():
        conditions.append(
            or_(
                Product.attributes.contains({key: value}),
                Product.attributes.contains({key: [value]}),
                ProductVariant.attributes.contains({key: value}),
                ProductVariant.attributes.contains({key: [value]}),
            )
        )
    return conditions


async def _candidates(
    session: AsyncSession, query: SearchQuery, text: str, vector: Sequence[float]
) -> list[_Candidate]:
    """Fused chunks that pass the filters, with their product (≤ 2 × DEPTH rows)."""
    in_scope = and_(
        KbChunk.store_id == query.store_id,
        KbChunk.source_type.in_(SEARCHED_SOURCES),
    )

    # Full text: the query's terms OR-ed (N3, A9). No lexeme → an empty arm.
    q = select(or_tsquery(text).label("query")).cte("q")
    rank_cd = func.ts_rank_cd(KbChunk.tsv, q.c.query)
    fts_order = (rank_cd.desc(), KbChunk.id)
    fts = (
        select(
            KbChunk.id.label("chunk_id"),
            func.row_number().over(order_by=fts_order).label("rank"),
        )
        .select_from(KbChunk)
        .join(q, KbChunk.tsv.op("@@")(q.c.query))
        .where(in_scope)
        .order_by(*fts_order)
        .limit(DEPTH)
        .cte("fts")
    )

    # Vector: ordered by distance alone, so the HNSW index can serve the LIMIT;
    # ties go to the lower chunk id in the ranking only (A9).
    distance = KbChunk.embedding.cosine_distance(list(vector)).label("distance")
    nearest = (
        select(KbChunk.id, distance)
        .where(in_scope)
        .order_by(distance)
        .limit(DEPTH)
        .subquery("nearest")
    )
    vec = select(
        nearest.c.id.label("chunk_id"),
        func.row_number()
        .over(order_by=(nearest.c.distance, nearest.c.id))
        .label("rank"),
    ).cte("vec")

    arms = union_all(
        select(fts.c.chunk_id, fts.c.rank), select(vec.c.chunk_id, vec.c.rank)
    ).subquery("arms")
    fused = (
        select(
            arms.c.chunk_id,
            func.sum(1.0 / cast(RRF_K + arms.c.rank, Double)).label("score"),
        )
        .group_by(arms.c.chunk_id)
        .cte("fused")
    )

    # Filters after the fusion (D-005). The inner join to products drops the
    # chunks of a deleted product; a reviews chunk's source_id is its product.
    filters: list[ColumnElement[bool]] = []
    if query.category is not None:
        filters.append(Category.slug == query.category)
    if query.brand is not None:
        filters.append(
            func.unaccent(func.lower(Product.brand))
            == func.unaccent(func.lower(query.brand))
        )
    if variant_match := _variant_match(query):
        filters.append(
            exists().where(
                ProductVariant.product_id == Product.id,
                ProductVariant.archived_at.is_(None),  # Q-017
                *variant_match,
            )
        )
    statement = (
        select(
            Product.id,
            fused.c.chunk_id,
            KbChunk.source_type,
            KbChunk.chunk_index,
            fused.c.score,
        )
        .select_from(fused)
        .join(KbChunk, KbChunk.id == fused.c.chunk_id)
        .join(
            Product,
            and_(Product.id == KbChunk.source_id, Product.store_id == query.store_id),
        )
        .join(Category, Category.id == Product.category_id)
        .where(*filters)
    )
    result = await session.execute(statement)
    return [
        _Candidate(
            product_id=row.id,
            chunk=ChunkHit(
                id=row.chunk_id,
                source_type=row.source_type,
                chunk_index=row.chunk_index,
            ),
            score=float(row.score),
        )
        for row in result
    ]


def _group(
    candidates: Sequence[_Candidate], limit: int
) -> list[tuple[int, float, list[ChunkHit]]]:
    """Per product: its best chunk's score; ties to the lower product id (N2)."""
    by_product: dict[int, list[_Candidate]] = {}
    for candidate in candidates:
        by_product.setdefault(candidate.product_id, []).append(candidate)
    grouped = []
    for product_id, own in by_product.items():
        own.sort(key=lambda c: (-c.score, c.chunk.id))
        grouped.append((product_id, own[0].score, [c.chunk for c in own]))
    grouped.sort(key=lambda g: (-g[1], g[0]))
    return grouped[:limit]


async def _details(
    session: AsyncSession,
    query: SearchQuery,
    chosen: Sequence[tuple[int, float, list[ChunkHit]]],
) -> list[ProductHit]:
    """Live product and variant fields for the chosen products (D-006, D-010)."""
    product_ids = [product_id for product_id, _, _ in chosen]
    products = {
        row.id: row
        for row in await session.execute(
            select(
                Product.id,
                Product.name,
                Product.brand,
                Product.rating_avg,
                Product.rating_count,
                Category.slug,
                Category.name.label("category_name"),
            )
            .join(Category, Category.id == Product.category_id)
            .where(Product.id.in_(product_ids))
        )
    }
    # Only the variants that pass the variant filters; all when none is given.
    variants: dict[int, list[VariantHit]] = {}
    for row in await session.execute(
        select(
            ProductVariant.id,
            ProductVariant.product_id,
            ProductVariant.attributes,
            ProductVariant.price_minor,
            ProductVariant.stock,
        )
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            ProductVariant.product_id.in_(product_ids),
            ProductVariant.archived_at.is_(None),  # Q-017
            *_variant_match(query),
        )
        .order_by(ProductVariant.id)
    ):
        variants.setdefault(row.product_id, []).append(
            VariantHit(
                id=row.id,
                attributes=row.attributes,
                price_minor=row.price_minor,
                stock=row.stock,
            )
        )
    hits = []
    for product_id, score, chunks in chosen:
        product: Any = products[product_id]
        hits.append(
            ProductHit(
                product_id=product_id,
                name=product.name,
                brand=product.brand,
                category_slug=product.slug,
                category_name=product.category_name,
                rating_avg=product.rating_avg,
                rating_count=product.rating_count,
                score=score,
                chunks=chunks,
                variants=variants.get(product_id, []),
            )
        )
    return hits
