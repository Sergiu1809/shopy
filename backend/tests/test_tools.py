"""The six read tools on a committed database (GH-20 N7–N13, B2, A10–A17; C-003,
PATTERN-002, PATTERN-003, D-006, D-010).

Each test builds the context the way GH-21 will (`tool_context_for`), calls
`run_tool(name, arguments, ctx)` and reads the quoted-data envelope. The embedding
provider is the stub; `stub.calls` counts paid calls. Search order is fixed by the
chunk vectors (`tool_data.make_catalog`: hoodie, tee, lamp for `QUERY`).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.tools import (
    ToolContext,
    ToolResult,
    run_tool,
    short_description,
    tool_context_for,
)
from app.indexing.embeddings import EmbeddingError
from app.search import CostCapReached, QueryEmbeddingCache, SearchConfigError
from tests.indexing_data import (
    ENV,
    add_ledger,
    execute,
    ledger_rows,
    make_policy,
    make_product,
    make_review,
    make_shop,
    make_variant,
    scalar,
)
from tests.search_data import Chunk, add_products, insert_chunks, ranked_vectors
from tests.stubs import StubEmbeddingProvider, stub_vector
from tests.test_search_injection import INJECTIONS
from tests.tool_data import (
    HOODIE_DESCRIPTION,
    NOTE,
    QUERY,
    Catalog,
    add_image,
    catalog_variants,
    index_products,
    make_catalog,
    make_customer,
    set_preferences,
)

Sessionmaker = async_sessionmaker[AsyncSession]
POLICY_KINDS = ["shipping", "returns", "warranty", "payment", "size_guide"]


# --- helpers --------------------------------------------------------------------------


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def catalog(sm: Sessionmaker) -> Catalog:
    return await make_catalog(sm)


@pytest.fixture
async def user_id(sm: Sessionmaker, catalog: Catalog) -> int:
    return await make_customer(sm)


@pytest.fixture
def stub() -> StubEmbeddingProvider:
    return StubEmbeddingProvider()


async def make_context(
    sm: Sessionmaker,
    user_id: int,
    stub: StubEmbeddingProvider,
    env: dict[str, str] = ENV,
) -> ToolContext:
    return await tool_context_for(
        sm,
        user_id=user_id,
        embedding_provider=stub,
        cache=QueryEmbeddingCache(),
        env=env,
    )


@pytest.fixture
async def ctx(
    sm: Sessionmaker, user_id: int, stub: StubEmbeddingProvider
) -> ToolContext:
    return await make_context(sm, user_id, stub)


def quoted(result: ToolResult, source: str) -> Any:
    """The `data` of a successful result; the envelope checked exactly (N13)."""
    assert isinstance(result, ToolResult)
    assert result.is_error is False, result.content
    envelope = json.loads(result.content)
    assert envelope == {
        "type": "quoted_data",
        "source": source,
        "note": NOTE,
        "data": envelope["data"],
    }
    return envelope["data"]


def tool_error(result: ToolResult, code: str) -> None:
    assert result.is_error is True
    body = json.loads(result.content)
    assert set(body) == {"type", "code", "message"}
    assert (body["type"], body["code"]) == ("tool_error", code)


async def search(ctx: ToolContext, **arguments: Any) -> dict[str, Any]:
    result = await run_tool("search_products", {"query": QUERY, **arguments}, ctx)
    data: dict[str, Any] = quoted(result, "product")
    assert set(data) == {"products", "preferences_applied"}
    return data


def product_ids(data: dict[str, Any]) -> list[int]:
    return [p["id"] for p in data["products"]]


def variant_ids(data: dict[str, Any], product_id: int) -> list[int]:
    [product] = [p for p in data["products"] if p["id"] == product_id]
    return [v["id"] for v in product["variants"]]


# --- the context (N12, A16) -----------------------------------------------------------


async def test_tool_context_for_resolves_the_store_server_side(
    sm: Sessionmaker, catalog: Catalog, user_id: int, stub: StubEmbeddingProvider
) -> None:
    await make_shop(sm)  # a later store: never chosen
    cache = QueryEmbeddingCache()

    ctx = await tool_context_for(
        sm, user_id=user_id, embedding_provider=stub, cache=cache, env=ENV
    )

    assert ctx.store_id == catalog.shop.store_id  # the lowest stores.id
    assert ctx.user_id == user_id
    assert ctx.cache is cache
    assert ctx.embedding_provider is stub
    assert ctx.sessionmaker is sm
    assert ctx.env == ENV


async def test_tool_context_for_without_a_store_raises(
    sm: Sessionmaker, stub: StubEmbeddingProvider
) -> None:
    """Review round 1: pins the existing branch (no store row at all)."""
    assert await scalar(sm, "SELECT count(*) FROM stores") == 0

    with pytest.raises(LookupError):
        await tool_context_for(
            sm,
            user_id=1,
            embedding_provider=stub,
            cache=QueryEmbeddingCache(),
            env=ENV,
        )


# --- search_products: shape (N7, A12) -------------------------------------------------


async def test_search_products_shape(ctx: ToolContext, catalog: Catalog) -> None:
    data = await search(ctx)

    variants = catalog_variants(catalog)
    assert data["preferences_applied"] == []
    assert data["products"] == [
        {
            "id": catalog.hoodie,
            "name": "Hanorac Nike",
            "brand": "Nike",
            "category": {"slug": "clothing", "name": "Îmbrăcăminte"},
            "rating_avg": "4.30",
            "rating_count": 12,
            "short_description": "Hanorac cu glugă.",
            "matched_chunk_ids": [catalog.chunks[catalog.hoodie]],
            "variants": [
                variants[catalog.hoodie_s_black],
                variants[catalog.hoodie_m_black],
                variants[catalog.hoodie_m_white],
            ],
        },
        {
            "id": catalog.tee,
            "name": "Tricou Adidas",
            "brand": "Adidas",
            "category": {"slug": "clothing", "name": "Îmbrăcăminte"},
            "rating_avg": "3.50",
            "rating_count": 2,
            "short_description": "Tricou din bumbac.",
            "matched_chunk_ids": [catalog.chunks[catalog.tee]],
            "variants": [variants[catalog.tee_l_white]],
        },
        {
            "id": catalog.lamp,
            "name": "Lampă de birou",
            "brand": "Philips",
            "category": {"slug": "home", "name": "Casă"},
            "rating_avg": None,
            "rating_count": 0,
            "short_description": "Lampă LED cu braț reglabil.",
            "matched_chunk_ids": [catalog.chunks[catalog.lamp]],
            "variants": [variants[catalog.lamp_black]],
        },
    ]


async def test_search_products_never_sends_sku_or_full_description(
    ctx: ToolContext, catalog: Catalog
) -> None:
    result = await run_tool("search_products", {"query": QUERY}, ctx)

    assert "HAN-S-NEG" not in result.content
    assert "sku" not in result.content
    assert HOODIE_DESCRIPTION not in result.content


async def test_search_products_one_embedding_call_with_user_id(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    user_id: int,
    stub: StubEmbeddingProvider,
) -> None:
    await search(ctx)
    await search(ctx)  # the session cache serves the second

    assert stub.calls == [[QUERY]]
    rows = await ledger_rows(sm)
    assert [(r.user_id, r.operation) for r in rows] == [(user_id, "embedding")]


async def test_search_products_live_price_and_stock(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    await execute(
        sm,
        "UPDATE product_variants SET price_minor = 9000, stock = 1 WHERE id = :id",
        id=catalog.tee_l_white,
    )

    data = await search(ctx)

    [tee] = [p for p in data["products"] if p["id"] == catalog.tee]
    assert [(v["price_minor"], v["stock"]) for v in tee["variants"]] == [(9000, 1)]


@pytest.mark.parametrize(("limit", "expected"), [(None, 5), (7, 7), (10, 10)])
async def test_search_products_limit(
    sm: Sessionmaker,
    user_id: int,
    stub: StubEmbeddingProvider,
    catalog: Catalog,
    limit: int | None,
    expected: int,
) -> None:
    # Nine more products after the catalog's three: twelve in vector order.
    extra = await add_products(sm, catalog.shop, [5] * 9)
    await index_products(sm, catalog.shop, extra, offset=3)
    ctx = await make_context(sm, user_id, stub)

    data = await search(ctx, **({} if limit is None else {"limit": limit}))

    assert (
        product_ids(data)
        == [catalog.hoodie, catalog.tee, catalog.lamp, *extra][:expected]
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hanorac cu glugă. Material moale.", "Hanorac cu glugă."),
        ("Ce zici? Bun.", "Ce zici?"),
        ("Super! Și ieftin.", "Super!"),
        ("Ecran de 1.5 inch. Baterie mare.", "Ecran de 1.5 inch."),
        ("Doar atât.", "Doar atât."),
        ("Fără punct la final", "Fără punct la final"),
        ("Prima.\nA doua.", "Prima."),
        ("a" * 199 + ".", "a" * 199 + "."),  # 200 characters: kept whole
        ("abcde " * 40 + "final.", "abcde " * 32 + "abcde…"),
    ],
    ids=[
        "period",
        "question",
        "exclamation",
        "decimal-point",
        "one-sentence",
        "no-end",
        "newline",
        "exactly-200",
        "cut-at-a-word",
    ],
)
def test_short_description(text: str, expected: str) -> None:
    result = short_description(text)

    assert result == expected
    assert len(result) <= 200


def test_short_description_cut_is_at_most_200() -> None:
    long_sentence = " ".join(["cuvânt"] * 80)  # 559 characters, no sentence end

    result = short_description(long_sentence)

    assert len(result) <= 200
    assert result.endswith("…")
    assert result.removesuffix("…") == long_sentence[: len(result) - 1]
    assert long_sentence[len(result) - 1] == " "  # cut at a word boundary


# --- search_products: filters (N8, A9) ------------------------------------------------


async def test_search_filters_category(ctx: ToolContext, catalog: Catalog) -> None:
    assert product_ids(await search(ctx, filters={"category": "home"})) == [
        catalog.lamp
    ]
    assert product_ids(await search(ctx, filters={"category": "clothing"})) == [
        catalog.hoodie,
        catalog.tee,
    ]


@pytest.mark.parametrize("brand", ["Adidas", "adidas", "ADIDAS", "Adidás"])
async def test_search_filters_brand(
    ctx: ToolContext, catalog: Catalog, brand: str
) -> None:
    assert product_ids(await search(ctx, filters={"brand": brand})) == [catalog.tee]


@pytest.mark.parametrize("color", ["negru", "Negru", "NEGRU"])
async def test_search_filters_color_is_lowercased(
    ctx: ToolContext, catalog: Catalog, color: str
) -> None:
    data = await search(ctx, filters={"color": color})

    assert product_ids(data) == [catalog.hoodie, catalog.lamp]
    assert variant_ids(data, catalog.hoodie) == [
        catalog.hoodie_s_black,
        catalog.hoodie_m_black,
    ]


async def test_search_filters_size_is_exact(ctx: ToolContext, catalog: Catalog) -> None:
    data = await search(ctx, filters={"size": "M"})

    assert product_ids(data) == [catalog.hoodie]
    assert variant_ids(data, catalog.hoodie) == [
        catalog.hoodie_m_black,
        catalog.hoodie_m_white,
    ]
    assert product_ids(await search(ctx, filters={"size": "m"})) == []


async def test_search_filters_max_price(ctx: ToolContext, catalog: Catalog) -> None:
    data = await search(ctx, filters={"max_price_minor": 24999})

    assert product_ids(data) == [catalog.hoodie, catalog.tee, catalog.lamp]
    assert variant_ids(data, catalog.hoodie) == [
        catalog.hoodie_s_black,
        catalog.hoodie_m_black,
    ]
    assert product_ids(await search(ctx, filters={"max_price_minor": 9998})) == []


async def test_search_filters_in_stock_only(ctx: ToolContext, catalog: Catalog) -> None:
    data = await search(ctx, filters={"in_stock_only": True})

    assert product_ids(data) == [catalog.hoodie, catalog.tee, catalog.lamp]
    assert variant_ids(data, catalog.hoodie) == [
        catalog.hoodie_s_black,
        catalog.hoodie_m_white,
    ]


async def test_search_filters_together(ctx: ToolContext, catalog: Catalog) -> None:
    data = await search(
        ctx,
        filters={"category": "clothing", "color": "Negru", "in_stock_only": True},
    )

    assert product_ids(data) == [catalog.hoodie]
    assert variant_ids(data, catalog.hoodie) == [catalog.hoodie_s_black]


async def test_search_store_comes_from_the_context_only(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    other = await make_shop(sm)
    theirs = await make_product(sm, other, brand="Nike", name="Străin")
    await make_variant(sm, theirs, "OTHER-1")
    # Nearer to the query than anything in this store.
    await insert_chunks(
        sm, other.store_id, [Chunk(theirs, "Articol", stub_vector(QUERY))]
    )

    data = await search(ctx)

    assert theirs not in product_ids(data)
    assert product_ids(data) == [catalog.hoodie, catalog.tee, catalog.lamp]


# --- B2: the size preference ----------------------------------------------------------


SIZE_M = {"kind": "size", "category": "clothing", "value": "M"}


async def test_size_preference_applied_with_matching_category(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int
) -> None:
    await set_preferences(sm, user_id, {"clothing": "M"})

    data = await search(ctx, filters={"category": "clothing"})

    assert product_ids(data) == [catalog.hoodie]
    assert variant_ids(data, catalog.hoodie) == [
        catalog.hoodie_m_black,
        catalog.hoodie_m_white,
    ]
    assert data["preferences_applied"] == [SIZE_M]


async def test_size_preference_not_applied_without_category(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int
) -> None:
    await set_preferences(sm, user_id, {"clothing": "M"})

    data = await search(ctx)

    assert product_ids(data) == [catalog.hoodie, catalog.tee, catalog.lamp]
    assert len(variant_ids(data, catalog.hoodie)) == 3
    assert data["preferences_applied"] == []


async def test_size_preference_not_applied_for_another_category(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int
) -> None:
    await set_preferences(sm, user_id, {"clothing": "M"})

    data = await search(ctx, filters={"category": "home"})

    assert product_ids(data) == [catalog.lamp]
    assert data["preferences_applied"] == []


async def test_size_preference_not_applied_with_a_size_filter(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int
) -> None:
    await set_preferences(sm, user_id, {"clothing": "M"})

    data = await search(ctx, filters={"category": "clothing", "size": "L"})

    assert product_ids(data) == [catalog.tee]
    assert data["preferences_applied"] == []


async def test_size_preference_falls_back_when_nothing_matches(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    user_id: int,
    stub: StubEmbeddingProvider,
) -> None:
    await set_preferences(sm, user_id, {"clothing": "XXL"})

    data = await search(ctx, filters={"category": "clothing"})

    # Searched again without it; not reported; one paid call in total (A11).
    assert product_ids(data) == [catalog.hoodie, catalog.tee]
    assert len(variant_ids(data, catalog.hoodie)) == 3
    assert data["preferences_applied"] == []
    assert stub.calls == [[QUERY]]
    assert len(await ledger_rows(sm)) == 1


async def test_size_preference_is_read_live(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int
) -> None:
    await set_preferences(sm, user_id, {"clothing": "L"})
    first = await search(ctx, filters={"category": "clothing"})
    await execute(
        sm,
        'UPDATE user_preferences SET sizes = \'{"clothing": "M"}\' WHERE user_id = :u',
        u=user_id,
    )

    second = await search(ctx, filters={"category": "clothing"})

    assert product_ids(first) == [catalog.tee]
    assert product_ids(second) == [catalog.hoodie]


async def test_size_preference_of_another_user_is_ignored(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    other = await make_customer(sm, "other@example.ro")
    await set_preferences(sm, other, {"clothing": "L"}, ["Philips"])

    data = await search(ctx, filters={"category": "clothing"})

    assert product_ids(data) == [catalog.hoodie, catalog.tee]
    assert data["preferences_applied"] == []


# --- B2: brand preferences ------------------------------------------------------------


async def test_brand_preference_reorders_never_filters(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int
) -> None:
    await set_preferences(sm, user_id, brands=["Philips"])

    data = await search(ctx)

    assert product_ids(data) == [catalog.lamp, catalog.hoodie, catalog.tee]
    assert data["preferences_applied"] == [{"kind": "brand", "value": "Philips"}]


async def test_brand_preference_is_stable(
    sm: Sessionmaker, user_id: int, stub: StubEmbeddingProvider, catalog: Catalog
) -> None:
    second_nike = await make_product(sm, catalog.shop, brand="Nike", name="Tricou")
    await make_variant(sm, second_nike, "TRI-NIKE", attributes={"size": "S"})
    await index_products(sm, catalog.shop, [second_nike], offset=3)
    await set_preferences(sm, user_id, brands=["Nike"])
    ctx = await make_context(sm, user_id, stub)

    data = await search(ctx)

    assert product_ids(data) == [catalog.hoodie, second_nike, catalog.tee, catalog.lamp]
    # Reported once, though two of its products are in the results.
    assert data["preferences_applied"] == [{"kind": "brand", "value": "Nike"}]


@pytest.mark.parametrize("saved", ["adidas", "ADIDAS", "Adidás"])
async def test_brand_preference_ignores_case_and_accents(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int, saved: str
) -> None:
    await set_preferences(sm, user_id, brands=[saved])

    data = await search(ctx)

    assert product_ids(data) == [catalog.tee, catalog.hoodie, catalog.lamp]
    # Reported with the saved text (A10).
    assert data["preferences_applied"] == [{"kind": "brand", "value": saved}]


async def test_brand_preference_not_applied_with_a_brand_filter(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int
) -> None:
    await set_preferences(sm, user_id, brands=["Philips"])

    data = await search(ctx, filters={"brand": "Nike"})

    assert product_ids(data) == [catalog.hoodie]
    assert data["preferences_applied"] == []


async def test_brand_preference_reported_only_when_present(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int
) -> None:
    await set_preferences(sm, user_id, brands=["Reebok", "Adidas"])

    data = await search(ctx)

    assert product_ids(data) == [catalog.tee, catalog.hoodie, catalog.lamp]
    assert data["preferences_applied"] == [{"kind": "brand", "value": "Adidas"}]


async def test_brand_preferences_several(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int
) -> None:
    await set_preferences(sm, user_id, brands=["Philips", "Adidas"])

    data = await search(ctx)

    # Preferred products first, each group in search order.
    assert product_ids(data) == [catalog.tee, catalog.lamp, catalog.hoodie]
    applied = sorted(data["preferences_applied"], key=lambda p: p["value"])
    assert applied == [
        {"kind": "brand", "value": "Adidas"},
        {"kind": "brand", "value": "Philips"},
    ]


async def test_no_preferences_row(ctx: ToolContext, catalog: Catalog) -> None:
    data = await search(ctx, filters={"category": "clothing"})

    assert product_ids(data) == [catalog.hoodie, catalog.tee]
    assert data["preferences_applied"] == []


async def test_size_and_brand_together(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, user_id: int
) -> None:
    await set_preferences(sm, user_id, {"clothing": "M"}, ["Nike"])

    data = await search(ctx, filters={"category": "clothing"})

    assert product_ids(data) == [catalog.hoodie]
    assert data["preferences_applied"] == [
        SIZE_M,
        {"kind": "brand", "value": "Nike"},
    ]


# --- get_product (A12) ----------------------------------------------------------------


async def test_get_product_shape(
    ctx: ToolContext, catalog: Catalog, stub: StubEmbeddingProvider
) -> None:
    result = await run_tool("get_product", {"product_id": catalog.hoodie}, ctx)

    variants = catalog_variants(catalog)
    assert quoted(result, "product") == {
        "id": catalog.hoodie,
        "name": "Hanorac Nike",
        "brand": "Nike",
        "category": {"slug": "clothing", "name": "Îmbrăcăminte"},
        "description": HOODIE_DESCRIPTION,
        "attributes": {"material": "bumbac"},
        "rating_avg": "4.30",
        "rating_count": 12,
        "variants": [
            variants[catalog.hoodie_s_black],
            variants[catalog.hoodie_m_black],
            variants[catalog.hoodie_m_white],
        ],
    }
    assert "HAN-S-NEG" not in result.content  # no SKU
    assert stub.calls == []


async def test_get_product_live_price(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    await execute(
        sm,
        "UPDATE product_variants SET price_minor = 19999, stock = 0 WHERE id = :id",
        id=catalog.lamp_black,
    )

    data = quoted(
        await run_tool("get_product", {"product_id": catalog.lamp}, ctx), "product"
    )

    assert [(v["price_minor"], v["stock"]) for v in data["variants"]] == [(19999, 0)]


async def test_get_product_unknown_id_not_found(
    ctx: ToolContext, catalog: Catalog
) -> None:
    result = await run_tool("get_product", {"product_id": 987654}, ctx)

    tool_error(result, "not_found")


async def test_get_product_another_stores_product_not_found(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    other = await make_shop(sm)
    theirs = await make_product(sm, other)

    result = await run_tool("get_product", {"product_id": theirs}, ctx)

    tool_error(result, "not_found")


# --- get_reviews (N9, A13) ------------------------------------------------------------


def day(n: int) -> datetime:
    """Noon UTC, n days ago: the date is the same in every time zone of Europe."""
    noon = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    return noon - timedelta(days=n)


async def reviews(ctx: ToolContext, **arguments: Any) -> list[dict[str, Any]]:
    result = await run_tool("get_reviews", arguments, ctx)
    data = quoted(result, "reviews")
    assert set(data) == {"product_id", "reviews"}
    assert data["product_id"] == arguments["product_id"]
    found: list[dict[str, Any]] = data["reviews"]
    return found


async def test_get_reviews_newest_first_default_5(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, stub: StubEmbeddingProvider
) -> None:
    ids = [
        await make_review(sm, catalog.hoodie, title=f"R{n}", created_at=day(n))
        for n in range(7)
    ]
    await make_review(sm, catalog.tee, created_at=day(0))  # another product

    found = await reviews(ctx, product_id=catalog.hoodie)

    assert [r["id"] for r in found] == ids[:5]
    assert stub.calls == []


async def test_get_reviews_shape(
    ctx: ToolContext, catalog: Catalog, sm: Sessionmaker
) -> None:
    when = day(3)
    review_id = await make_review(
        sm,
        catalog.hoodie,
        rating=4,
        title="Călduros",
        body="Ține de cald iarna.",
        author="Ion D.",
        created_at=when,
    )

    found = await reviews(ctx, product_id=catalog.hoodie)

    assert found == [
        {
            "id": review_id,
            "author": "Ion D.",
            "rating": 4,
            "title": "Călduros",
            "body": "Ține de cald iarna.",
            "created_at": when.date().isoformat(),
        }
    ]


async def test_get_reviews_limit(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    ids = [await make_review(sm, catalog.hoodie, created_at=day(n)) for n in range(17)]

    assert [
        r["id"] for r in await reviews(ctx, product_id=catalog.hoodie, limit=15)
    ] == ids[:15]
    assert [
        r["id"] for r in await reviews(ctx, product_id=catalog.hoodie, limit=1)
    ] == ids[:1]


async def test_get_reviews_same_day_newest_id_first(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    when = day(1)
    first = await make_review(sm, catalog.hoodie, created_at=when)
    second = await make_review(sm, catalog.hoodie, created_at=when)

    found = await reviews(ctx, product_id=catalog.hoodie)

    assert [r["id"] for r in found] == [second, first]


async def test_get_reviews_query_ranks_matching_first(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, stub: StubEmbeddingProvider
) -> None:
    newest = await make_review(
        sm, catalog.hoodie, title="Super", body="Îmi place.", created_at=day(0)
    )
    twice = await make_review(
        sm,
        catalog.hoodie,
        title="Fermoar",
        body="Fermoarul s-a stricat, fermoar slab.",
        created_at=day(5),
    )
    once = await make_review(
        sm, catalog.hoodie, title="Bun", body="Fermoar ok.", created_at=day(3)
    )

    found = await reviews(ctx, product_id=catalog.hoodie, query="fermoar")

    # Matching first by relevance, then the rest newest first: not a filter.
    assert [r["id"] for r in found] == [twice, once, newest]
    assert stub.calls == []


async def test_get_reviews_query_equal_rank_newest_first(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    older = await make_review(
        sm, catalog.hoodie, body="Mărime mică.", created_at=day(4)
    )
    newer = await make_review(
        sm, catalog.hoodie, body="Mărime mică.", created_at=day(2)
    )
    other = await make_review(
        sm, catalog.hoodie, body="Culoare frumoasă.", created_at=day(0)
    )

    found = await reviews(ctx, product_id=catalog.hoodie, query="marime")

    assert [r["id"] for r in found] == [newer, older, other]


async def test_get_reviews_query_diacritics_optional(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    plain = await make_review(
        sm, catalog.hoodie, body="Totul e bine.", created_at=day(0)
    )
    match = await make_review(
        sm,
        catalog.hoodie,
        title="Țesătura",
        body="Țesătură plăcută.",
        created_at=day(6),
    )

    found = await reviews(ctx, product_id=catalog.hoodie, query="tesatura")

    assert [r["id"] for r in found] == [match, plain]


async def test_get_reviews_query_matches_the_title(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    plain = await make_review(sm, catalog.hoodie, title="Ok", created_at=day(0))
    titled = await make_review(
        sm, catalog.hoodie, title="Glugă mare", body="Bun.", created_at=day(9)
    )

    found = await reviews(ctx, product_id=catalog.hoodie, query="gluga")

    assert [r["id"] for r in found] == [titled, plain]


async def test_get_reviews_none(ctx: ToolContext, catalog: Catalog) -> None:
    assert await reviews(ctx, product_id=catalog.lamp) == []


async def test_get_reviews_not_found(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    other = await make_shop(sm)
    theirs = await make_product(sm, other)
    await make_review(sm, theirs)

    tool_error(await run_tool("get_reviews", {"product_id": 987654}, ctx), "not_found")
    tool_error(await run_tool("get_reviews", {"product_id": theirs}, ctx), "not_found")


# --- search_product_info (N10, A14) ---------------------------------------------------


async def test_search_product_info_labels_each_chunk(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    user_id: int,
    stub: StubEmbeddingProvider,
) -> None:
    lamp = await make_product(sm, catalog.shop, brand="Philips", name="Veioză")
    vectors = ranked_vectors(stub_vector("Cât de groasă e?"), 2)
    review_chunk, product_chunk = await insert_chunks(
        sm,
        catalog.shop.store_id,
        [
            Chunk(lamp, "Recenzii: lumină caldă", vectors[0], "reviews"),
            Chunk(lamp, "Nume: Veioză", vectors[1], "product"),
        ],
    )

    result = await run_tool(
        "search_product_info",
        {"product_id": lamp, "question": "Cât de groasă e?"},
        ctx,
    )

    data = quoted(result, "product_info")
    assert data == {
        "product_id": lamp,
        "chunks": [
            {
                "id": review_chunk,
                "source_type": "reviews",
                "text": "Recenzii: lumină caldă",
            },
            {"id": product_chunk, "source_type": "product", "text": "Nume: Veioză"},
        ],
    }
    assert stub.calls == [["Cât de groasă e?"]]
    rows = await ledger_rows(sm)
    assert [(r.user_id, r.operation) for r in rows] == [(user_id, "embedding")]


async def test_search_product_info_unknown_product_no_call(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    stub: StubEmbeddingProvider,
) -> None:
    other = await make_shop(sm)
    theirs = await make_product(sm, other)
    await insert_chunks(sm, other.store_id, [Chunk(theirs, "Text", stub_vector("x"))])

    for product_id in (987654, theirs):
        result = await run_tool(
            "search_product_info", {"product_id": product_id, "question": "x"}, ctx
        )
        tool_error(result, "not_found")

    assert stub.calls == []
    assert await ledger_rows(sm) == []


async def test_search_product_info_no_chunks_no_call(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    stub: StubEmbeddingProvider,
) -> None:
    unindexed = await make_product(sm, catalog.shop, name="Neindexat")

    result = await run_tool(
        "search_product_info", {"product_id": unindexed, "question": "Ce mărime?"}, ctx
    )

    assert quoted(result, "product_info") == {"product_id": unindexed, "chunks": []}
    assert stub.calls == []
    assert await ledger_rows(sm) == []


# --- get_policy -----------------------------------------------------------------------


async def test_get_policy_each_kind(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    for kind in POLICY_KINDS:
        await make_policy(
            sm, catalog.shop, kind=kind, title=f"Titlu {kind}", body=f"Text {kind}."
        )
    other = await make_shop(sm)
    await make_policy(sm, other, kind="returns", title="Străin", body="Alt magazin.")

    for kind in POLICY_KINDS:
        result = await run_tool("get_policy", {"kind": kind}, ctx)
        assert quoted(result, "policy") == {
            "kind": kind,
            "title": f"Titlu {kind}",
            "body": f"Text {kind}.",
        }


async def test_get_policy_invalid_kind(ctx: ToolContext, catalog: Catalog) -> None:
    tool_error(
        await run_tool("get_policy", {"kind": "privacy"}, ctx), "invalid_arguments"
    )


async def test_get_policy_missing_kind_not_found(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    """Review round 1: pins the existing branch; another store's policy never counts."""
    other = await make_shop(sm)
    await make_policy(sm, other, kind="warranty", title="Străin", body="Alt magazin.")

    result = await run_tool("get_policy", {"kind": "warranty"}, ctx)

    tool_error(result, "not_found")
    assert "Străin" not in result.content


# --- show_images (N11) ----------------------------------------------------------------


async def test_show_images_empty(ctx: ToolContext, catalog: Catalog) -> None:
    result = await run_tool("show_images", {"product_id": catalog.hoodie}, ctx)

    assert quoted(result, "product_images") == {
        "product_id": catalog.hoodie,
        "images": [],
    }


async def test_show_images_ordered_without_url(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    third = await add_image(sm, catalog.hoodie, 2, "Spate")
    first = await add_image(sm, catalog.hoodie, 1, "Față")
    second = await add_image(sm, catalog.hoodie, 1, None)
    await add_image(sm, catalog.tee, 0, "Alt produs")

    result = await run_tool("show_images", {"product_id": catalog.hoodie}, ctx)

    assert quoted(result, "product_images") == {
        "product_id": catalog.hoodie,
        "images": [
            {"id": first, "alt_text": "Față", "position": 1},
            {"id": second, "alt_text": None, "position": 1},
            {"id": third, "alt_text": "Spate", "position": 2},
        ],
    }
    assert "storage_key" not in result.content
    assert "secret-key" not in result.content
    assert "url" not in result.content


async def test_show_images_not_found(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    other = await make_shop(sm)
    theirs = await make_product(sm, other)

    tool_error(await run_tool("show_images", {"product_id": 987654}, ctx), "not_found")
    tool_error(await run_tool("show_images", {"product_id": theirs}, ctx), "not_found")


# --- typed errors propagate (N12, A17) ------------------------------------------------


def env_without(name: str) -> dict[str, str]:
    return {k: v for k, v in ENV.items() if k != name}


@pytest.mark.parametrize("tool", ["search_products", "search_product_info"])
async def test_cost_errors_propagate(
    sm: Sessionmaker, catalog: Catalog, user_id: int, tool: str
) -> None:
    arguments = (
        {"query": QUERY}
        if tool == "search_products"
        else {"product_id": catalog.hoodie, "question": QUERY}
    )

    unconfigured = await make_context(
        sm, user_id, StubEmbeddingProvider(), env_without("OPENAI_API_KEY")
    )
    with pytest.raises(SearchConfigError):
        await run_tool(tool, arguments, unconfigured)

    failing = await make_context(
        sm, user_id, StubEmbeddingProvider(fail_with=EmbeddingError("openai X (500)"))
    )
    with pytest.raises(EmbeddingError):
        await run_tool(tool, arguments, failing)

    await add_ledger(sm, "1")
    stub = StubEmbeddingProvider()
    capped = await make_context(sm, user_id, stub)
    with pytest.raises(CostCapReached):
        await run_tool(tool, arguments, capped)
    assert stub.calls == []


# --- brief test 18 through the tools (PATTERN-008) ------------------------------------


TABLES = [
    "stores",
    "users",
    "products",
    "product_variants",
    "kb_chunks",
    "user_preferences",
]


async def table_counts(sm: Sessionmaker) -> dict[str, int]:
    counts = {}
    for table in TABLES:
        assert await scalar(sm, "SELECT to_regclass(:t) IS NOT NULL", t=table) is True
        counts[table] = int(await scalar(sm, f"SELECT count(*) FROM {table}"))
    return counts


@pytest.mark.parametrize("injection", INJECTIONS)
async def test_tool_injection(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, injection: str
) -> None:
    before = await table_counts(sm)

    calls = [
        ("search_products", {"query": injection}),
        ("search_products", {"query": QUERY, "filters": {"brand": injection}}),
        ("search_products", {"query": QUERY, "filters": {"color": injection}}),
        ("search_products", {"query": QUERY, "filters": {"size": injection}}),
        ("get_reviews", {"product_id": catalog.hoodie, "query": injection}),
        ("search_product_info", {"product_id": catalog.hoodie, "question": injection}),
    ]
    for name, arguments in calls:
        result = await run_tool(name, arguments, ctx)
        assert result.is_error is False, (name, result.content)

    filtered = [
        quoted(
            await run_tool("search_products", {"query": QUERY, "filters": f}, ctx),
            "product",
        )
        for f in ({"brand": injection}, {"color": injection}, {"size": injection})
    ]
    assert all(data["products"] == [] for data in filtered)
    assert await table_counts(sm) == before
