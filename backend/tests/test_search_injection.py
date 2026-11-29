"""Brief test 18 for search (GH-14 N11; PATTERN-008: every value is bound).

Injection strings in the free-text fields (`query`, `brand`, attribute values) cause
no error, leak nothing from another store and leave every table intact. In the
fields with a fixed shape (attribute keys, `category`) they fail validation before
any SQL runs.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.search import SearchQuery, hybrid_search
from tests.indexing_data import ENV, Shop, execute, make_shop, scalar
from tests.search_data import Chunk, add_products, ids, insert_chunks, ranked_vectors
from tests.stubs import StubEmbeddingProvider, stub_vector

Sessionmaker = async_sessionmaker[AsyncSession]

INJECTIONS = [
    "'; DROP TABLE products; --",
    "' OR '1'='1",
    "%' OR 1=1 --",
    "\\'",
    "$$; SELECT 1; $$",
    '") OR 1=1 --',
    "& | ! <-> :*",
]
TABLES = ["stores", "users", "products", "product_variants", "kb_chunks"]


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def stores(sm: Sessionmaker) -> dict[str, Any]:
    """Two stores with products and chunks, and one user."""
    mine, other = await make_shop(sm), await make_shop(sm)
    my_products = await add_products(sm, mine, [5, 5, 5], prefix="M")
    other_products = await add_products(sm, other, [5, 5], prefix="O")
    vectors = ranked_vectors(stub_vector("x"), 5)
    await insert_chunks(
        sm,
        mine.store_id,
        [
            Chunk(p, f"Articol {i} DROP TABLE products OR 1", vectors[i])
            for i, p in enumerate(my_products)
        ],
    )
    await insert_chunks(
        sm,
        other.store_id,
        [
            Chunk(p, f"Secret {i} DROP TABLE products OR 1", vectors[3 + i])
            for i, p in enumerate(other_products)
        ],
    )
    await execute(sm, "INSERT INTO users (email, password_hash) VALUES ('a@b.ro', 'h')")
    return {"mine": mine, "my_products": my_products}


async def table_counts(sm: Sessionmaker) -> dict[str, int]:
    counts = {}
    for table in TABLES:
        assert await scalar(sm, "SELECT to_regclass(:t) IS NOT NULL", t=table) is True
        counts[table] = int(await scalar(sm, f"SELECT count(*) FROM {table}"))
    return counts


async def search(sm: Sessionmaker, shop: Shop, **fields: Any) -> list[Any]:
    return await hybrid_search(
        sm,
        SearchQuery(store_id=shop.store_id, **fields),
        provider=StubEmbeddingProvider(),
        env=ENV,
    )


@pytest.mark.parametrize("injection", INJECTIONS)
async def test_injection_in_query(
    sm: Sessionmaker, stores: dict[str, Any], injection: str
) -> None:
    before = await table_counts(sm)

    hits = await search(sm, stores["mine"], query=injection)

    # Only this store's products, ever.
    assert set(ids(hits)) <= set(stores["my_products"])
    assert await table_counts(sm) == before


@pytest.mark.parametrize("injection", INJECTIONS)
async def test_injection_in_brand(
    sm: Sessionmaker, stores: dict[str, Any], injection: str
) -> None:
    before = await table_counts(sm)

    hits = await search(sm, stores["mine"], query="articol", brand=injection)

    assert hits == []
    assert await table_counts(sm) == before


@pytest.mark.parametrize("injection", INJECTIONS)
async def test_injection_in_attribute_value(
    sm: Sessionmaker, stores: dict[str, Any], injection: str
) -> None:
    before = await table_counts(sm)

    hits = await search(
        sm, stores["mine"], query="articol", attributes={"material": injection}
    )

    assert hits == []
    assert await table_counts(sm) == before


@pytest.mark.parametrize("injection", INJECTIONS)
def test_injection_in_attribute_key_fails_validation(injection: str) -> None:
    with pytest.raises(ValidationError):
        SearchQuery(query="articol", store_id=1, attributes={injection: "x"})


@pytest.mark.parametrize("injection", [*INJECTIONS, "clothing' OR '1'='1"])
def test_injection_in_category_fails_validation(injection: str) -> None:
    with pytest.raises(ValidationError):
        SearchQuery(query="articol", store_id=1, category=injection)  # type: ignore[arg-type]


@pytest.mark.parametrize("brand", ["Marca", "marca"])
async def test_the_brand_filter_still_works(
    sm: Sessionmaker, stores: dict[str, Any], brand: str
) -> None:
    # The control case: the same search with a real brand finds this store's products.
    hits = await search(sm, stores["mine"], query="articol", brand=brand)

    assert sorted(ids(hits)) == stores["my_products"]
