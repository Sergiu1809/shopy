"""Hybrid ranking inside one product (GH-20 N10, A14; D-005, PATTERN-011,
PATTERN-021): `product_info_chunks(sessionmaker, store_id=…, product_id=…,
question=…, provider=stub, env=ENV, cache=…, user_id=…)`.

On a committed database per test (`indexing_db`). Chunks are inserted with chosen
vectors, so each test knows every vector rank; full-text ranks come from how often
`WORD` repeats. Scores follow RRF (k = 60) over that product's `product` and
`reviews` chunks only: a chunk at rank r of an arm adds 1 / (60 + r).
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.search import (
    CostCapReached,
    InfoChunk,
    QueryEmbeddingCache,
    SearchConfigError,
    product_info_chunks,
)
from tests.indexing_data import (
    ENV,
    Shop,
    add_ledger,
    ledger_rows,
    make_product,
    make_shop,
)
from tests.search_data import Chunk, insert_chunks, ranked_vectors
from tests.stubs import StubEmbeddingProvider, stub_vector
from tests.tool_data import make_customer

Sessionmaker = async_sessionmaker[AsyncSession]
WORD = "zarnex"  # a lexeme no fixture text holds unless a test puts it there


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def shop(sm: Sessionmaker) -> Shop:
    return await make_shop(sm)


@pytest.fixture
async def user_id(sm: Sessionmaker) -> int:
    return await make_customer(sm)


async def info(
    sm: Sessionmaker,
    shop: Shop,
    product_id: int,
    question: str = WORD,
    *,
    stub: StubEmbeddingProvider | None = None,
    user_id: int | None = None,
    cache: QueryEmbeddingCache | None = None,
    env: dict[str, str] = ENV,
    limit: int | None = None,
) -> list[InfoChunk]:
    extra = {} if limit is None else {"limit": limit}
    return await product_info_chunks(
        sm,
        store_id=shop.store_id,
        product_id=product_id,
        question=question,
        provider=stub or StubEmbeddingProvider(),
        env=env,
        cache=cache,
        user_id=user_id,
        **extra,
    )


async def ranked_fixture(sm: Sessionmaker, shop: Shop) -> dict[str, int]:
    """Product P with four chunks, plus chunks that are nearer and match better but
    are out of scope: a policy chunk whose source id is P, and another product's.

    Vector ranks within P: c1 1, c4 2, c2 3, c3 4. Full-text ranks within P:
    c3 1 (three times WORD), c2 2 (once). RRF: c3 1/61 + 1/64 > c2 1/62 + 1/63 >
    c1 1/61 > c4 1/62.
    """
    product = await make_product(sm, shop, name="Hanorac")
    other = await make_product(sm, shop, name="Altul")
    v = ranked_vectors(stub_vector(WORD), 6)
    policy, foreign, c1, c4, c2, c3 = await insert_chunks(
        sm,
        shop.store_id,
        [
            Chunk(product, " ".join([WORD] * 5), v[0], "policy"),
            Chunk(other, " ".join([WORD] * 5), v[1], "product"),
            Chunk(product, "Nume: Hanorac", v[2], "product", 0),
            Chunk(product, "Recenzii: altceva", v[3], "reviews", 1),
            Chunk(product, f"Descriere {WORD}", v[4], "product", 1),
            Chunk(product, f"Recenzii {WORD} {WORD} {WORD}", v[5], "reviews", 0),
        ],
    )
    return {
        "product": product,
        "other": other,
        "policy": policy,
        "foreign": foreign,
        "c1": c1,
        "c2": c2,
        "c3": c3,
        "c4": c4,
    }


async def test_top_3_by_rrf_within_the_product(sm: Sessionmaker, shop: Shop) -> None:
    ids = await ranked_fixture(sm, shop)

    found = await info(sm, shop, ids["product"])

    assert [c.id for c in found] == [ids["c3"], ids["c2"], ids["c1"]]
    assert [c.source_type for c in found] == ["reviews", "product", "product"]
    assert found[0].text == f"Recenzii {WORD} {WORD} {WORD}"


async def test_limit(sm: Sessionmaker, shop: Shop) -> None:
    ids = await ranked_fixture(sm, shop)

    found = await info(sm, shop, ids["product"], limit=4)

    assert [c.id for c in found] == [ids["c3"], ids["c2"], ids["c1"], ids["c4"]]


async def test_policy_and_other_products_are_excluded(
    sm: Sessionmaker, shop: Shop
) -> None:
    ids = await ranked_fixture(sm, shop)

    found = await info(sm, shop, ids["product"], limit=10)

    assert {c.id for c in found} == {ids["c1"], ids["c2"], ids["c3"], ids["c4"]}
    assert {c.source_type for c in found} <= {"product", "reviews"}


async def test_another_stores_product_gives_nothing(
    sm: Sessionmaker, shop: Shop
) -> None:
    ids = await ranked_fixture(sm, shop)
    other = await make_shop(sm)
    stub = StubEmbeddingProvider()

    assert await info(sm, other, ids["product"], stub=stub) == []
    assert stub.calls == []


async def test_one_paid_call_with_the_user(
    sm: Sessionmaker, shop: Shop, user_id: int
) -> None:
    ids = await ranked_fixture(sm, shop)
    stub = StubEmbeddingProvider()
    cache = QueryEmbeddingCache()

    await info(
        sm, shop, ids["product"], f"  {WORD} ", stub=stub, user_id=user_id, cache=cache
    )
    await info(sm, shop, ids["product"], WORD, stub=stub, user_id=user_id, cache=cache)

    # Normalized, then served from the session cache the second time.
    assert stub.calls == [[WORD]]
    rows = await ledger_rows(sm)
    assert [(r.user_id, r.provider, r.operation) for r in rows] == [
        (user_id, "openai", "embedding")
    ]


async def test_no_chunks_no_call(sm: Sessionmaker, shop: Shop) -> None:
    product = await make_product(sm, shop)
    stub = StubEmbeddingProvider()

    assert await info(sm, shop, product, stub=stub) == []
    assert stub.calls == []
    assert await ledger_rows(sm) == []


async def test_unknown_product_no_call(sm: Sessionmaker, shop: Shop) -> None:
    stub = StubEmbeddingProvider()

    assert await info(sm, shop, 987654, stub=stub) == []
    assert stub.calls == []


async def test_only_policy_chunks_no_call(sm: Sessionmaker, shop: Shop) -> None:
    product = await make_product(sm, shop)
    await insert_chunks(
        sm, shop.store_id, [Chunk(product, "Livrare", stub_vector(WORD), "policy")]
    )
    stub = StubEmbeddingProvider()

    assert await info(sm, shop, product, stub=stub) == []
    assert stub.calls == []


async def test_typed_errors(sm: Sessionmaker, shop: Shop) -> None:
    ids = await ranked_fixture(sm, shop)
    stub = StubEmbeddingProvider()
    no_key = {k: v for k, v in ENV.items() if k != "OPENAI_API_KEY"}

    with pytest.raises(SearchConfigError):
        await info(sm, shop, ids["product"], stub=stub, env=no_key)
    await add_ledger(sm, "1")
    with pytest.raises(CostCapReached):
        await info(sm, shop, ids["product"], stub=stub)

    assert stub.calls == []
