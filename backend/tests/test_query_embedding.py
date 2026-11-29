"""The query embedding of a search: cost gate, ledger row, typed errors, the cache
(GH-14 B4, B5, A5, A6, A12, A13; PATTERN-011, PATTERN-018, D-019).

Everything runs through `hybrid_search` on a committed database (`indexing_db`), so
the ledger row is read back from another session, exactly as the caller would see
it. The provider is always the stub; `stub.calls == []` proves no paid call.
"""

from __future__ import annotations

import unicodedata
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.indexing.embeddings import EmbeddingError as IndexingEmbeddingError
from app.search import (
    CostCapReached,
    EmbeddingError,
    ProductHit,
    QueryEmbeddingCache,
    SearchConfigError,
    SearchQuery,
    hybrid_search,
)
from app.usage.ledger import ConfigError
from app.usage.ledger import CostCapReached as LedgerCostCapReached
from tests.indexing_data import (
    ENV,
    MODEL,
    Shop,
    add_ledger,
    execute,
    ledger_rows,
    make_product,
    make_shop,
    make_variant,
    scalar,
)
from tests.search_data import Chunk, insert_chunks
from tests.stubs import StubEmbeddingProvider, stub_vector

Sessionmaker = async_sessionmaker[AsyncSession]
PRICE = "PRICE_OPENAI_EMBEDDING_EUR_PER_1M_TOKENS"
CAP = "DAILY_COST_CAP_EUR"


def env(**overrides: str | None) -> dict[str, str]:
    """ENV with some variables replaced (a value) or removed (None)."""
    result = dict(ENV)
    for name, value in overrides.items():
        if value is None:
            result.pop(name, None)
        else:
            result[name] = value
    return result


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def shop(sm: Sessionmaker) -> Shop:
    """One indexed product, so a successful search returns a hit."""
    shop = await make_shop(sm)
    product = await make_product(sm, shop)
    await make_variant(sm, product, "CLO-1")
    await insert_chunks(
        sm,
        shop.store_id,
        [Chunk(product, "Nume: Hanorac", stub_vector("Nume: Hanorac"))],
    )
    return shop


async def search(
    sm: Sessionmaker,
    shop: Shop,
    stub: StubEmbeddingProvider,
    text: str = "hanorac negru",
    *,
    environ: dict[str, str] | None = None,
    cache: QueryEmbeddingCache | None = None,
    user_id: int | None = None,
) -> list[ProductHit]:
    return await hybrid_search(
        sm,
        SearchQuery(query=text, store_id=shop.store_id),
        provider=stub,
        env=ENV if environ is None else environ,
        cache=cache,
        user_id=user_id,
    )


async def ledger_count(sm: Sessionmaker) -> int:
    return int(await scalar(sm, "SELECT count(*) FROM usage_ledger"))


# --- exports (A8) ---------------------------------------------------------------------


def test_error_types() -> None:
    assert EmbeddingError is IndexingEmbeddingError
    assert CostCapReached is LedgerCostCapReached
    assert issubclass(SearchConfigError, ConfigError)


# --- the call and its ledger row (B4, PATTERN-011, PATTERN-018) -----------------------


async def test_ledger_row_after_the_call(sm: Sessionmaker, shop: Shop) -> None:
    stub = StubEmbeddingProvider(total_tokens=1234)

    hits = await search(sm, shop, stub)

    assert len(hits) == 1
    assert stub.calls == [["hanorac negru"]]
    [row] = await ledger_rows(sm)  # another session: the row is committed
    assert row.user_id is None
    assert row.provider == "openai"
    assert row.operation == "embedding"
    assert row.units == 1234
    # 1234 tokens at 0.02 EUR per 1M tokens.
    assert row.estimated_cost_eur == Decimal("0.00002468")


async def test_user_id_is_recorded(sm: Sessionmaker, shop: Shop) -> None:
    await execute(sm, "INSERT INTO users (email, password_hash) VALUES ('a@b.ro', 'h')")
    user_id = int(await scalar(sm, "SELECT id FROM users WHERE email = 'a@b.ro'"))

    await search(sm, shop, StubEmbeddingProvider(), user_id=user_id)

    [row] = await ledger_rows(sm)
    assert row.user_id == user_id


async def test_embedded_text_is_the_normalized_query(
    sm: Sessionmaker, shop: Shop
) -> None:
    stub = StubEmbeddingProvider()

    await search(sm, shop, stub, "  hanorac \t  negru\n")

    assert stub.calls == [["hanorac negru"]]


async def test_each_search_without_a_cache_calls_again(
    sm: Sessionmaker, shop: Shop
) -> None:
    stub = StubEmbeddingProvider()

    await search(sm, shop, stub)
    await search(sm, shop, stub)

    assert len(stub.calls) == 2
    assert await ledger_count(sm) == 2


async def test_below_the_cap_the_call_is_made(sm: Sessionmaker, shop: Shop) -> None:
    await add_ledger(sm, "0.99999999")
    stub = StubEmbeddingProvider()

    await search(sm, shop, stub)

    assert len(stub.calls) == 1
    assert await ledger_count(sm) == 2


# --- no paid call allowed: typed errors (B4, A6) --------------------------------------


@pytest.mark.parametrize("spent", ["1", "1.5"], ids=["at", "over"])
async def test_cap_reached_makes_no_call(
    sm: Sessionmaker, shop: Shop, spent: str
) -> None:
    await add_ledger(sm, spent)
    stub = StubEmbeddingProvider()

    with pytest.raises(CostCapReached) as raised:
        await search(sm, shop, stub)

    assert str(raised.value) == "daily cost cap reached"
    assert stub.calls == []
    assert await ledger_count(sm) == 1


async def test_cap_counts_every_provider(sm: Sessionmaker, shop: Shop) -> None:
    await add_ledger(sm, "0.6", provider="anthropic")
    await add_ledger(sm, "0.4", provider="openai")
    stub = StubEmbeddingProvider()

    with pytest.raises(CostCapReached):
        await search(sm, shop, stub)

    assert stub.calls == []


async def test_yesterdays_spending_does_not_count(sm: Sessionmaker, shop: Shop) -> None:
    await add_ledger(
        sm, "5", created_at_sql="date_trunc('day', now(), 'UTC') - interval '1 second'"
    )
    stub = StubEmbeddingProvider()

    await search(sm, shop, stub)

    assert len(stub.calls) == 1


async def test_cap_from_env(sm: Sessionmaker, shop: Shop) -> None:
    await add_ledger(sm, "0.5")
    stub = StubEmbeddingProvider()

    with pytest.raises(CostCapReached):
        await search(sm, shop, stub, environ=env(**{CAP: "0.5"}))

    assert stub.calls == []


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"EMBEDDING_MODEL": None}, "EMBEDDING_MODEL is not set"),
        ({"EMBEDDING_MODEL": ""}, "EMBEDDING_MODEL is not set"),
        ({"OPENAI_API_KEY": None}, "OPENAI_API_KEY is not set"),
        ({"OPENAI_API_KEY": " "}, "OPENAI_API_KEY is not set"),
        ({PRICE: None}, f"{PRICE} is not set"),
        ({PRICE: ""}, f"{PRICE} is not set"),
        ({PRICE: "abc"}, f"{PRICE} is invalid"),
        ({PRICE: "0"}, f"{PRICE} is invalid"),
        ({PRICE: "-0.02"}, f"{PRICE} is invalid"),
        ({PRICE: "NaN"}, f"{PRICE} is invalid"),
        ({CAP: "abc"}, f"{CAP} is invalid"),
        ({CAP: "-1"}, f"{CAP} is invalid"),
        # A6: model, key, price, cap; the first problem wins.
        (
            {"EMBEDDING_MODEL": None, "OPENAI_API_KEY": None, PRICE: None},
            "EMBEDDING_MODEL is not set",
        ),
        ({"OPENAI_API_KEY": None, PRICE: None}, "OPENAI_API_KEY is not set"),
        ({PRICE: "abc", CAP: "abc"}, f"{PRICE} is invalid"),
    ],
    ids=lambda value: repr(value)[:50],
)
async def test_config_problem_makes_no_call(
    sm: Sessionmaker, shop: Shop, overrides: dict[str, Any], message: str
) -> None:
    stub = StubEmbeddingProvider()

    with pytest.raises(SearchConfigError) as raised:
        await search(sm, shop, stub, environ=env(**overrides))

    assert str(raised.value) == message
    assert stub.calls == []
    assert await ledger_count(sm) == 0


async def test_unset_cap_defaults_to_one_euro(sm: Sessionmaker, shop: Shop) -> None:
    await add_ledger(sm, "1")
    stub = StubEmbeddingProvider()

    with pytest.raises(CostCapReached):
        await search(sm, shop, stub, environ=env(**{CAP: None}))

    assert stub.calls == []


async def test_provider_error_writes_no_ledger_row(
    sm: Sessionmaker, shop: Shop
) -> None:
    stub = StubEmbeddingProvider(fail_with=EmbeddingError("openai APIError (500)"))

    with pytest.raises(EmbeddingError):
        await search(sm, shop, stub)

    assert len(stub.calls) == 1
    assert await ledger_count(sm) == 0


async def test_wrong_vector_size_writes_the_row_then_fails(
    sm: Sessionmaker, shop: Shop
) -> None:
    stub = StubEmbeddingProvider(dim=1535)

    with pytest.raises(EmbeddingError):
        await search(sm, shop, stub)

    assert len(stub.calls) == 1
    assert await ledger_count(sm) == 1


# --- the per-session cache (B5, A5) ---------------------------------------------------


async def test_cache_hit_makes_no_call_and_no_ledger_row(
    sm: Sessionmaker, shop: Shop
) -> None:
    stub = StubEmbeddingProvider()
    cache = QueryEmbeddingCache()

    first = await search(sm, shop, stub, cache=cache)
    second = await search(sm, shop, stub, cache=cache)

    assert len(stub.calls) == 1
    assert await ledger_count(sm) == 1
    assert second == first
    assert cache.get(MODEL, "hanorac negru") == pytest.approx(
        stub_vector("hanorac negru")
    )


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("hanorac negru", "  hanorac   negru "),
        ("hanorac\tnegru", "hanorac negru"),
        (unicodedata.normalize("NFD", "geacă neagră"), "geacă neagră"),
    ],
    ids=["spaces", "tab", "nfd"],
)
async def test_cache_key_is_the_normalized_query(
    sm: Sessionmaker, shop: Shop, first: str, second: str
) -> None:
    stub = StubEmbeddingProvider()
    cache = QueryEmbeddingCache()

    await search(sm, shop, stub, first, cache=cache)
    await search(sm, shop, stub, second, cache=cache)

    assert len(stub.calls) == 1


async def test_cache_keeps_case(sm: Sessionmaker, shop: Shop) -> None:
    stub = StubEmbeddingProvider()
    cache = QueryEmbeddingCache()

    await search(sm, shop, stub, "hanorac negru", cache=cache)
    await search(sm, shop, stub, "Hanorac negru", cache=cache)

    assert stub.calls == [["hanorac negru"], ["Hanorac negru"]]
    assert await ledger_count(sm) == 2


async def test_cache_key_includes_the_model(sm: Sessionmaker, shop: Shop) -> None:
    cache = QueryEmbeddingCache()
    first = StubEmbeddingProvider()
    other = StubEmbeddingProvider(model="text-embedding-3-large")

    await search(sm, shop, first, cache=cache)
    await search(sm, shop, other, cache=cache)

    assert len(first.calls) == 1
    assert len(other.calls) == 1


async def test_cache_hit_is_served_at_the_cap(sm: Sessionmaker, shop: Shop) -> None:
    stub = StubEmbeddingProvider()
    cache = QueryEmbeddingCache()
    await search(sm, shop, stub, cache=cache)
    await add_ledger(sm, "1")

    hits = await search(sm, shop, stub, cache=cache)

    assert len(hits) == 1
    assert len(stub.calls) == 1
    with pytest.raises(CostCapReached):
        await search(sm, shop, stub, "alt text", cache=cache)


async def test_cache_hit_is_served_with_a_config_problem(
    sm: Sessionmaker, shop: Shop
) -> None:
    stub = StubEmbeddingProvider()
    cache = QueryEmbeddingCache()
    await search(sm, shop, stub, cache=cache)

    hits = await search(sm, shop, stub, cache=cache, environ=env(OPENAI_API_KEY=None))

    assert len(hits) == 1
    assert len(stub.calls) == 1


@pytest.mark.parametrize(
    "stub",
    [
        StubEmbeddingProvider(fail_with=EmbeddingError("openai APIError (500)")),
        StubEmbeddingProvider(dim=1535),
    ],
    ids=["provider-error", "wrong-size"],
)
async def test_a_failed_call_caches_nothing(
    sm: Sessionmaker, shop: Shop, stub: StubEmbeddingProvider
) -> None:
    cache = QueryEmbeddingCache()

    with pytest.raises(EmbeddingError):
        await search(sm, shop, stub, cache=cache)

    assert cache.get(MODEL, "hanorac negru") is None
