"""The search input and its result (GH-14 N4, N5; PATTERN-006, PATTERN-001).

`SearchQuery` is the only input; the P3 tools fill it from IDs, enums and the
customer's words (PATTERN-002). Every field type reuses the catalog ones, so a key,
a category or a price means the same here as in the seed and the admin routes.
"""

from decimal import Decimal
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    StringConstraints,
)

from app.schemas.catalog import CategorySlug, Count, Id, Key, Text

MAX_QUERY_CHARS = 500
MAX_ATTRIBUTE_FILTERS = 10
MAX_LIMIT = 50

QueryText = Annotated[
    StrictStr,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY_CHARS),
]
# Exact JSON match (B2): "30" is not 30, "true" is not true (PATTERN-016).
AttributeFilter = Text | StrictInt | StrictBool


class SearchQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: QueryText
    store_id: Id  # resolved by the caller
    category: CategorySlug | None = None
    brand: Text | None = None  # equality, case- and accent-insensitive
    attributes: Annotated[
        dict[Key, AttributeFilter], Field(max_length=MAX_ATTRIBUTE_FILTERS)
    ] = {}
    max_price_minor: Count | None = None  # bani, VAT included
    in_stock_only: StrictBool = False
    limit: Annotated[StrictInt, Field(ge=1, le=MAX_LIMIT)] = 10


class _Hit(BaseModel):
    model_config = ConfigDict(frozen=True)


class ChunkHit(_Hit):
    id: int
    source_type: str  # product or reviews
    chunk_index: int


class VariantHit(_Hit):
    """Read live from product_variants (D-006, D-010)."""

    id: int
    attributes: dict[str, Any]
    price_minor: int
    stock: int


class ProductHit(_Hit):
    """One product; no description, so the P3 tool decides what to show (N5)."""

    product_id: int
    name: str
    brand: str
    category_slug: str
    category_name: str
    rating_avg: Decimal | None
    rating_count: int
    score: float  # the best fused (RRF) score of its chunks
    chunks: list[ChunkHit]  # best first, then by id
    variants: list[VariantHit]  # those passing the variant filters, by id
