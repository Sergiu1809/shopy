"""Index status for the admin (GH-15 B4): the products against their chunks and rows.

Row states follow the worker (GH-13, PATTERN-018):
- pending: not done and fewer than MAX_ATTEMPTS failed attempts (a row held back by
  the cost cap or missing configuration stays at 0 attempts with `last_error` set);
- given up: not done and MAX_ATTEMPTS reached, counted only while no later row of the
  same source (by the claim order `enqueued_at`, `id`) has finished. Given-up rows are
  never closed; a new row is the retry.
`last_error` is that of the newest row of a source in one of those two states.

Six small reads at READ COMMITTED (A9); bound parameters only (PATTERN-008).
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import and_, exists, func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.indexing.outbox import MAX_ATTEMPTS
from app.models import KbChunk, Product, ReindexOutbox
from app.schemas.indexing import (
    IndexStatusItem,
    IndexStatusPage,
    IndexSummary,
    ReviewsStatus,
    SourceStatus,
)

PRODUCT_SOURCES = ("product", "reviews")

_row = ReindexOutbox
_later = aliased(ReindexOutbox)

NOT_DONE = _row.done_at.is_(None)
PENDING = and_(NOT_DONE, _row.attempts < MAX_ATTEMPTS)
SUPERSEDED = (
    exists()
    .where(
        _later.source_type == _row.source_type,
        _later.source_id == _row.source_id,
        _later.done_at.is_not(None),
        tuple_(_later.enqueued_at, _later.id) > tuple_(_row.enqueued_at, _row.id),
    )
    .correlate(_row)
)
GIVEN_UP = and_(NOT_DONE, _row.attempts >= MAX_ATTEMPTS, ~SUPERSEDED)

# The product's own chunk: a product source always has exactly one (A6).
_chunk = aliased(KbChunk)
_PRODUCT_CHUNK = and_(
    _chunk.source_type == "product",
    _chunk.source_id == Product.id,
    _chunk.chunk_index == 0,
)


def _count(condition: Any) -> Any:
    return func.count().filter(condition)


async def read_index_status(
    db: AsyncSession, *, limit: int, offset: int
) -> IndexStatusPage:
    products = (
        await db.execute(
            select(
                func.count(),
                _count(_chunk.source_version == Product.version),
                _count(
                    and_(
                        _chunk.id.is_not(None),
                        _chunk.source_version.is_distinct_from(Product.version),
                    )
                ),
                _count(_chunk.id.is_(None)),
            )
            .select_from(Product)
            .outerjoin(_chunk, _PRODUCT_CHUNK)
        )
    ).one()
    rows = (
        await db.execute(select(_count(PENDING), _count(GIVEN_UP)).where(NOT_DONE))
    ).one()
    summary = IndexSummary(
        products=products[0],
        up_to_date=products[1],
        outdated=products[2],
        not_indexed=products[3],
        pending_rows=rows[0],
        given_up_rows=rows[1],
    )

    page = (
        await db.execute(
            select(Product.id, Product.name, Product.version, _chunk.source_version)
            .outerjoin(_chunk, _PRODUCT_CHUNK)
            .order_by(Product.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    ids = [row.id for row in page]
    counts, errors, review_chunks = (
        await _page_details(db, ids) if ids else ({}, {}, {})
    )

    def source(source_type: str, product_id: int) -> tuple[int, int, str | None]:
        pending, given_up = counts.get((source_type, product_id), (0, 0))
        return pending, given_up, errors.get((source_type, product_id))

    items = []
    for product_id, name, version, indexed_version in page:
        pending, given_up, last_error = source("product", product_id)
        r_pending, r_given_up, r_last_error = source("reviews", product_id)
        items.append(
            IndexStatusItem(
                product_id=product_id,
                name=name,
                current_version=version,
                indexed_version=indexed_version,
                up_to_date=indexed_version is not None and indexed_version == version,
                product=SourceStatus(
                    pending=pending, given_up=given_up, last_error=last_error
                ),
                reviews=ReviewsStatus(
                    chunks=review_chunks.get(product_id, 0),
                    pending=r_pending,
                    given_up=r_given_up,
                    last_error=r_last_error,
                ),
            )
        )
    return IndexStatusPage(items=items, total=summary.products, summary=summary)


async def _page_details(
    db: AsyncSession, ids: Sequence[int]
) -> tuple[
    dict[tuple[str, int], tuple[int, int]],
    dict[tuple[str, int], str | None],
    dict[int, int],
]:
    """Row counts and `last_error` per (source_type, product id); reviews chunks."""
    of_page = and_(_row.source_type.in_(PRODUCT_SOURCES), _row.source_id.in_(ids))
    counted = await db.execute(
        select(_row.source_type, _row.source_id, _count(PENDING), _count(GIVEN_UP))
        .where(of_page, NOT_DONE)
        .group_by(_row.source_type, _row.source_id)
    )
    counts = {
        (source_type, source_id): (pending, given_up)
        for source_type, source_id, pending, given_up in counted
    }
    newest = await db.execute(
        select(_row.source_type, _row.source_id, _row.last_error)
        .ext(distinct_on(_row.source_type, _row.source_id))
        .where(of_page, or_(PENDING, GIVEN_UP))
        .order_by(
            _row.source_type,
            _row.source_id,
            _row.enqueued_at.desc(),
            _row.id.desc(),
        )
    )
    errors = {
        (source_type, source_id): last_error
        for source_type, source_id, last_error in newest
    }
    chunked = await db.execute(
        select(KbChunk.source_id, func.count())
        .where(KbChunk.source_type == "reviews", KbChunk.source_id.in_(ids))
        .group_by(KbChunk.source_id)
    )
    review_chunks = {source_id: count for source_id, count in chunked}
    return counts, errors, review_chunks
