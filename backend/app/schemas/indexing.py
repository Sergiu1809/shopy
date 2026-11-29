"""Admin reindex and index status responses (GH-15; brief §11, §14)."""

from pydantic import BaseModel


class ReindexOut(BaseModel):
    enqueued: int  # outbox rows added; the worker rebuilds them later (202)


class SourceStatus(BaseModel):
    """The outbox rows of one source that aren't done (GH-13 worker states)."""

    pending: int  # not done, fewer than MAX_ATTEMPTS failed attempts
    given_up: int  # not done, MAX_ATTEMPTS reached, no later row of it finished
    last_error: str | None  # of the newest of those rows, verbatim (≤ 500 characters)


class ReviewsStatus(BaseModel):
    chunks: int  # the product's reviews chunks in the index
    pending: int
    given_up: int
    last_error: str | None


class IndexStatusItem(BaseModel):
    product_id: int
    name: str
    current_version: int  # products.version
    indexed_version: int | None  # of the product's chunk; None = never indexed
    up_to_date: bool
    product: SourceStatus
    reviews: ReviewsStatus


class IndexSummary(BaseModel):
    """Every product and every outbox row (policies and deleted products too)."""

    products: int
    up_to_date: int
    outdated: int
    not_indexed: int
    pending_rows: int
    given_up_rows: int


class IndexStatusPage(BaseModel):
    items: list[IndexStatusItem]  # ordered by product id
    total: int  # every product
    summary: IndexSummary
