"""Hybrid search over the index (GH-14; brief §11, test 21; D-005, D-006, D-010).

`hybrid_search(sessionmaker, SearchQuery, provider=stub, env=ENV)` on a committed
database per test (`indexing_db`). Chunks are inserted with chosen vectors
(`ranked_vectors`), so every test knows each chunk's vector rank; full-text ranks
come from the text (a word repeated more often ranks higher under `ts_rank_cd`).
Scores are checked exactly against RRF (k = 60): a chunk at rank r of an arm adds
1 / (60 + r).

Test 21 indexes its three products through the real worker with the stub.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.search import ProductHit, SearchQuery, hybrid_search
from tests.indexing_data import (
    ENV,
    Shop,
    chunks,
    enqueue_row,
    execute,
    make_policy,
    make_product,
    make_shop,
    make_variant,
    rows,
    scalar,
)
from tests.search_data import (
    Chunk,
    add_products,
    ids,
    index_all,
    insert_chunks,
    make_category,
    query_vector,
    ranked_vectors,
)
from tests.stubs import StubEmbeddingProvider

Sessionmaker = async_sessionmaker[AsyncSession]
WORD = "zarnex"  # a lexeme no fixture text holds unless a test puts it there
NO_MATCH = "qwyzt"  # shares no lexeme with any fixture text


def rrf(*ranks: int) -> float:
    return sum(1.0 / (60 + r) for r in ranks)


async def search(
    sm: Sessionmaker,
    shop: Shop,
    query: str,
    stub: StubEmbeddingProvider | None = None,
    **fields: Any,
) -> list[ProductHit]:
    return await hybrid_search(
        sm,
        SearchQuery(query=query, store_id=shop.store_id, **fields),
        provider=stub or StubEmbeddingProvider(),
        env=ENV,
    )


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def shop(sm: Sessionmaker) -> Shop:
    return await make_shop(sm)


async def ranked_products(
    sm: Sessionmaker,
    shop: Shop,
    query: str,
    stocks: Sequence[int],
    texts: Sequence[str] | None = None,
) -> list[int]:
    """One product per stock; its product chunk is the i-th nearest to the query."""
    products = await add_products(sm, shop, stocks)
    vectors = ranked_vectors(query_vector(query), len(products))
    await insert_chunks(
        sm,
        shop.store_id,
        [
            Chunk(p, texts[i] if texts else f"Articol {i}", vectors[i])
            for i, p in enumerate(products)
        ],
    )
    return products


# --- scope (N1, A4, N9) ---------------------------------------------------------------


async def test_a_reviews_chunk_finds_its_product(sm: Sessionmaker, shop: Shop) -> None:
    [product] = await add_products(sm, shop, [5])
    [chunk_id] = await insert_chunks(
        sm,
        shop.store_id,
        [Chunk(product, "Recenzii", query_vector(NO_MATCH), "reviews")],
    )

    [hit] = await search(sm, shop, NO_MATCH)

    assert hit.product_id == product
    assert [(c.id, c.source_type) for c in hit.chunks] == [(chunk_id, "reviews")]


async def test_policy_chunks_are_never_searched(sm: Sessionmaker, shop: Shop) -> None:
    [product] = await add_products(sm, shop, [5])
    policy = await make_policy(sm, shop)
    vectors = ranked_vectors(query_vector(WORD), 3)
    product_chunk, _, _ = await insert_chunks(
        sm,
        shop.store_id,
        [
            Chunk(product, "Articol", vectors[2]),
            # A policy chunk with the product's id as source id, matching both arms.
            Chunk(product, f"{WORD} {WORD}", vectors[0], "policy"),
            Chunk(policy, f"{WORD} {WORD}", vectors[1], "policy", chunk_index=1),
        ],
    )

    [hit] = await search(sm, shop, WORD)

    assert hit.product_id == product
    assert [c.id for c in hit.chunks] == [product_chunk]
    # Rank 1 of the vector arm, since both policy chunks are outside the scope.
    assert hit.score == pytest.approx(rrf(1))


async def test_other_stores_are_never_searched(sm: Sessionmaker, shop: Shop) -> None:
    other = await make_shop(sm)
    [mine] = await add_products(sm, shop, [5])
    [theirs] = await add_products(sm, other, [5], prefix="O")
    vector = query_vector(WORD)
    await insert_chunks(sm, other.store_id, [Chunk(theirs, f"{WORD} {WORD}", vector)])
    await insert_chunks(sm, shop.store_id, [Chunk(mine, "Articol", vector)])

    assert ids(await search(sm, shop, WORD)) == [mine]
    assert ids(await search(sm, other, WORD)) == [theirs]


async def test_a_deleted_products_chunks_drop_out(sm: Sessionmaker, shop: Shop) -> None:
    kept, deleted = await ranked_products(sm, shop, WORD, [5, 5])
    await execute(sm, "DELETE FROM products WHERE id = :id", id=deleted)
    # The chunks stay until the worker removes them (B6 of GH-13).
    assert (
        await scalar(
            sm, "SELECT count(*) FROM kb_chunks WHERE source_id = :id", id=deleted
        )
        == 1
    )

    assert ids(await search(sm, shop, WORD)) == [kept]


async def test_an_unindexed_product_is_not_found(sm: Sessionmaker, shop: Shop) -> None:
    [indexed] = await ranked_products(sm, shop, WORD, [5])
    await add_products(sm, shop, [5], prefix="U")  # no chunk yet (N9)

    assert ids(await search(sm, shop, WORD)) == [indexed]


async def test_no_chunks_no_hits(sm: Sessionmaker, shop: Shop) -> None:
    await add_products(sm, shop, [5])

    assert await search(sm, shop, WORD) == []


# --- the arms (N3, A2, A9) ------------------------------------------------------------


async def test_fulltext_terms_are_ored(sm: Sessionmaker, shop: Shop) -> None:
    # Vector ranks: b first, a second. Only a holds one of the two query words.
    a, b = await add_products(sm, shop, [5, 5])
    vectors = ranked_vectors(query_vector(f"{WORD} quorbit"), 2)
    await insert_chunks(
        sm,
        shop.store_id,
        [Chunk(a, f"Articol {WORD}", vectors[1]), Chunk(b, "Articol", vectors[0])],
    )

    hits = await search(sm, shop, f"{WORD} quorbit")

    assert ids(hits) == [a, b]
    assert [h.score for h in hits] == pytest.approx([rrf(1, 2), rrf(1)])


async def test_fulltext_ranks_by_ts_rank_cd(sm: Sessionmaker, shop: Shop) -> None:
    # Same vector rank order as the ids; the word count reverses the full-text order.
    products = await ranked_products(
        sm, shop, WORD, [5, 5, 5], [WORD, f"{WORD} {WORD}", f"{WORD} {WORD} {WORD}"]
    )

    hits = await search(sm, shop, WORD)

    expected = {
        products[0]: rrf(1, 3),
        products[1]: rrf(2, 2),
        products[2]: rrf(3, 1),
    }
    assert {h.product_id: h.score for h in hits} == pytest.approx(expected)


async def test_diacritics_and_case_match_in_the_fulltext_arm(
    sm: Sessionmaker, shop: Shop
) -> None:
    # Vector: a first. Full text: only b holds the word, as "Detergenți".
    a, b = await ranked_products(
        sm, shop, "DETERGENTI", [5, 5], ["Articol", "Detergenți"]
    )

    hits = await search(sm, shop, "DETERGENTI")

    assert ids(hits) == [b, a]
    assert hits[0].score == pytest.approx(rrf(1, 2))


@pytest.mark.parametrize("query", ["?! …", "--- !!!", "…"])
async def test_a_query_without_lexemes_uses_the_vector_arm(
    sm: Sessionmaker, shop: Shop, query: str
) -> None:
    products = await ranked_products(
        sm, shop, query, [5, 5, 5], ["Articol ?!", "Articol …", "Articol"]
    )

    hits = await search(sm, shop, query)

    assert ids(hits) == products
    assert [h.score for h in hits] == pytest.approx([rrf(1), rrf(2), rrf(3)])


async def test_rrf_scores(sm: Sessionmaker, shop: Shop) -> None:
    # a: first in both arms; b: second in both; c: third in the vector arm only.
    a, b, c = await ranked_products(
        sm, shop, WORD, [5, 5, 5], [f"{WORD} {WORD}", WORD, "Articol"]
    )

    hits = await search(sm, shop, WORD)

    assert ids(hits) == [a, b, c]
    assert [h.score for h in hits] == pytest.approx([2 / 61, 2 / 62, 1 / 63])


# --- depth 100 per arm, unfiltered, then filters (B1, D-005) --------------------------


async def test_vector_depth_is_100(sm: Sessionmaker, shop: Shop) -> None:
    # 130 products by vector rank; only ranks 91-130 are in stock. The query shares
    # no lexeme with any chunk, so only the vector arm contributes.
    stocks = [0] * 90 + [3] * 40
    products = await ranked_products(sm, shop, NO_MATCH, stocks)

    hits = await search(sm, shop, NO_MATCH, in_stock_only=True, limit=50)

    # Ranks 101-130 are in stock too, but outside the arm's top 100.
    assert ids(hits) == products[90:100]
    assert [h.score for h in hits] == pytest.approx([rrf(r) for r in range(91, 101)])


async def test_fulltext_depth_is_100(sm: Sessionmaker, shop: Shop) -> None:
    # 100 out-of-stock decoys fill the vector arm's top 100 and never hold the word.
    # 130 products hold the word 130…1 times (full-text ranks 1-130), with vectors
    # after the decoys; only full-text ranks 91-130 are in stock.
    decoys = await add_products(sm, shop, [0] * 100, prefix="D")
    worded = await add_products(sm, shop, [0] * 90 + [3] * 40, prefix="W")
    vectors = ranked_vectors(query_vector(WORD), 230)
    await insert_chunks(
        sm,
        shop.store_id,
        [Chunk(p, f"Decoy {i}", vectors[i]) for i, p in enumerate(decoys)]
        + [
            Chunk(p, " ".join([WORD] * (130 - i)), vectors[100 + (129 - i)])
            for i, p in enumerate(worded)
        ],
    )

    hits = await search(sm, shop, WORD, in_stock_only=True, limit=50)

    assert ids(hits) == worded[90:100]
    assert [h.score for h in hits] == pytest.approx([rrf(r) for r in range(91, 101)])


@pytest.fixture
async def index_sm(indexing_db: str) -> AsyncIterator[Sessionmaker]:
    """Connections that avoid sequential scans and sorts wherever another path exists.

    At this size the planner would sort a sequential (or store_id index) scan, which
    is exact; with both discouraged, the vector arm is served by the HNSW index, whose
    scan stops at `hnsw.ef_search` rows unless the search raises it (B1, A3).
    """
    engine = create_async_engine(
        indexing_db,
        connect_args={
            "server_settings": {"enable_seqscan": "off", "enable_sort": "off"}
        },
    )
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def test_index_scan_reaches_the_depth(
    sm: Sessionmaker, shop: Shop, index_sm: Sessionmaker
) -> None:
    # 10 policy chunks nearest to the query, then 130 product chunks; only product
    # ranks 91-130 are in stock. Measured on this image with the index in use: the
    # scope drops the policy rows after the scan, so the arm holds 30 product chunks
    # at the default ef_search (40), 90 at ef_search 100 alone, and exactly the 100
    # nearest with ef_search 100 and an iterative scan.
    products = await add_products(sm, shop, [0] * 90 + [3] * 40)
    vectors = ranked_vectors(query_vector(NO_MATCH), 140)
    await insert_chunks(
        sm,
        shop.store_id,
        [Chunk(9_000_000 + i, f"Politica {i}", vectors[i], "policy") for i in range(10)]
        + [Chunk(p, f"Articol {i}", vectors[10 + i]) for i, p in enumerate(products)],
    )
    literal = "[" + ",".join(map(str, query_vector(NO_MATCH))) + "]"
    async with index_sm() as session:
        plan = (
            await session.execute(
                text(
                    "EXPLAIN SELECT id FROM kb_chunks WHERE store_id = :store_id"
                    " AND source_type IN ('product', 'reviews')"
                    f" ORDER BY embedding <=> '{literal}'::vector LIMIT 100"
                ),
                {"store_id": shop.store_id},
            )
        ).all()
    assert "Index Scan using ix_kb_chunks_embedding" in " ".join(
        str(row[0]) for row in plan
    )

    hits = await search(index_sm, shop, NO_MATCH, in_stock_only=True, limit=50)

    assert ids(hits) == products[90:100]


# --- filters (B2, B6, PATTERN-008) ----------------------------------------------------


async def one_product(
    sm: Sessionmaker,
    shop: Shop,
    variants: Sequence[dict[str, Any]],
    **values: Any,
) -> tuple[int, list[int]]:
    """A product with these variants and one product chunk near any query."""
    product = await make_product(sm, shop, **values)
    variant_ids = [
        await make_variant(sm, product, f"V-{product}-{i}", **variant)
        for i, variant in enumerate(variants)
    ]
    await insert_chunks(
        sm, shop.store_id, [Chunk(product, "Articol", query_vector(NO_MATCH))]
    )
    return product, variant_ids


async def found(sm: Sessionmaker, shop: Shop, **filters: Any) -> list[int]:
    return ids(await search(sm, shop, NO_MATCH, **filters))


async def test_filter_category(sm: Sessionmaker, shop: Shop) -> None:
    home_id = await make_category(sm, shop.store_id, "home", "Casă")
    home = Shop(shop.store_id, home_id, "Casă")
    clothing, _ = await one_product(sm, shop, [{}])
    pan, _ = await one_product(sm, home, [{}], name="Tigaie")

    assert await found(sm, shop, category="home") == [pan]
    assert await found(sm, shop, category="clothing") == [clothing]
    assert await found(sm, shop, category="small-electronics") == []


@pytest.mark.parametrize(
    ("brand", "matches"),
    [
        ("Ariel", "Ariel"),
        ("ariel", "Ariel"),
        ("ARIEL", "Ariel"),
        ("ala", "Ăla"),
        ("ĂLA", "Ăla"),
        ("l'oreal", "L'Oréal"),
        ("L'OREAL", "L'Oréal"),
        ("loreal", None),
        ("Arie", None),
        ("Ariel Color", None),
    ],
)
async def test_filter_brand_ignores_case_and_accents_only(
    sm: Sessionmaker, shop: Shop, brand: str, matches: str | None
) -> None:
    products = {
        name: (await one_product(sm, shop, [{}], brand=name))[0]
        for name in ["Ariel", "Ăla", "L'Oréal"]
    }

    expected = [] if matches is None else [products[matches]]
    assert await found(sm, shop, brand=brand) == expected


@pytest.mark.parametrize(
    ("max_price", "is_found"), [(2000, True), (1999, False), (5000, True)]
)
async def test_filter_max_price(
    sm: Sessionmaker, shop: Shop, max_price: int, is_found: bool
) -> None:
    product, _ = await one_product(
        sm, shop, [{"price_minor": 5000}, {"price_minor": 2000}]
    )

    assert await found(sm, shop, max_price_minor=max_price) == (
        [product] if is_found else []
    )


async def test_filter_in_stock(sm: Sessionmaker, shop: Shop) -> None:
    sold_out, _ = await one_product(sm, shop, [{"stock": 0}, {"stock": 0}])
    one_left, _ = await one_product(sm, shop, [{"stock": 0}, {"stock": 1}])

    assert await found(sm, shop, in_stock_only=True) == [one_left]
    assert set(await found(sm, shop, in_stock_only=False)) == {sold_out, one_left}


async def test_filter_price_and_stock_need_one_variant(
    sm: Sessionmaker, shop: Shop
) -> None:
    # B6: the cheap variant is sold out, the one in stock is too expensive.
    product, _ = await one_product(
        sm,
        shop,
        [{"price_minor": 1000, "stock": 0}, {"price_minor": 9000, "stock": 5}],
    )

    assert await found(sm, shop, max_price_minor=5000) == [product]
    assert await found(sm, shop, in_stock_only=True) == [product]
    assert await found(sm, shop, max_price_minor=5000, in_stock_only=True) == []


async def test_filter_attribute_and_price_need_one_variant(
    sm: Sessionmaker, shop: Shop
) -> None:
    product, _ = await one_product(
        sm,
        shop,
        [
            {"attributes": {"size": "M"}, "price_minor": 9000},
            {"attributes": {"size": "L"}, "price_minor": 1000},
        ],
    )

    assert await found(sm, shop, attributes={"size": "M"}, max_price_minor=5000) == []
    assert await found(sm, shop, attributes={"size": "L"}, max_price_minor=5000) == [
        product
    ]


async def test_filter_two_variant_attributes_need_one_variant(
    sm: Sessionmaker, shop: Shop
) -> None:
    product, _ = await one_product(
        sm,
        shop,
        [
            {"attributes": {"size": "M", "color": "negru"}},
            {"attributes": {"size": "L", "color": "alb"}},
        ],
    )

    assert await found(sm, shop, attributes={"size": "M", "color": "alb"}) == []
    assert await found(sm, shop, attributes={"size": "L", "color": "alb"}) == [product]


@pytest.mark.parametrize(
    ("attributes", "is_found"),
    [
        ({"material": "bumbac"}, True),  # product attribute
        ({"material": "lana"}, False),
        ({"size": "M"}, True),  # variant attribute
        ({"size": "XL"}, False),
        ({"material": "bumbac", "size": "M"}, True),  # product + that variant
        ({"material": "bumbac", "size": "XL"}, False),
        ({"surface": "inox"}, True),  # the product's list contains it
        ({"surface": "lemn"}, True),
        ({"surface": "sticla"}, False),
        ({"spf": 30}, True),
        ({"spf": "30"}, False),  # JSON comparison: 30 is not "30"
        ({"spf": 31}, False),
        ({"waterproof": True}, True),
        ({"waterproof": "true"}, False),
        ({"waterproof": False}, False),
        ({"unknown_key": "bumbac"}, False),
        ({"material": "Bumbac"}, False),  # exact match
    ],
    ids=lambda value: repr(value)[:40],
)
async def test_filter_attributes(
    sm: Sessionmaker, shop: Shop, attributes: dict[str, Any], is_found: bool
) -> None:
    product, _ = await one_product(
        sm,
        shop,
        [{"attributes": {"size": "M"}}, {"attributes": {"size": "L"}}],
        attributes={
            "material": "bumbac",
            "surface": ["inox", "lemn"],
            "spf": 30,
            "waterproof": True,
        },
    )

    assert await found(sm, shop, attributes=attributes) == (
        [product] if is_found else []
    )


async def test_filters_apply_together(sm: Sessionmaker, shop: Shop) -> None:
    home_id = await make_category(sm, shop.store_id, "home", "Casă")
    home = Shop(shop.store_id, home_id, "Casă")
    target, _ = await one_product(
        sm, home, [{"attributes": {"size": "M"}, "price_minor": 1000}], brand="Tefal"
    )
    await one_product(
        sm, shop, [{"attributes": {"size": "M"}, "price_minor": 1000}], brand="Tefal"
    )
    await one_product(
        sm, home, [{"attributes": {"size": "M"}, "price_minor": 1000}], brand="Ariel"
    )

    assert await found(
        sm,
        shop,
        category="home",
        brand="tefal",
        attributes={"size": "M"},
        max_price_minor=1000,
        in_stock_only=True,
    ) == [target]


# --- returned variants (N5, D-006, D-010) ---------------------------------------------


async def test_variants_all_when_no_variant_filter(
    sm: Sessionmaker, shop: Shop
) -> None:
    _, variants = await one_product(
        sm, shop, [{"stock": 0}, {"price_minor": 9000}, {"attributes": {"size": "L"}}]
    )

    [hit] = await search(sm, shop, NO_MATCH, category="clothing", brand="Nike")

    assert [v.id for v in hit.variants] == variants


async def test_variants_only_those_passing_the_filters(
    sm: Sessionmaker, shop: Shop
) -> None:
    _, (cheap_m, dear_m, cheap_l, sold_out_m) = await one_product(
        sm,
        shop,
        [
            {"attributes": {"size": "M"}, "price_minor": 1000},
            {"attributes": {"size": "M"}, "price_minor": 9000},
            {"attributes": {"size": "L"}, "price_minor": 1000},
            {"attributes": {"size": "M"}, "price_minor": 500, "stock": 0},
        ],
    )

    [hit] = await search(
        sm,
        shop,
        NO_MATCH,
        attributes={"size": "M"},
        max_price_minor=5000,
        in_stock_only=True,
    )

    assert [v.id for v in hit.variants] == [cheap_m]


async def test_product_attribute_filter_keeps_every_variant(
    sm: Sessionmaker, shop: Shop
) -> None:
    # Met by the product's own attributes: every variant qualifies.
    _, variants = await one_product(
        sm, shop, [{"attributes": {"size": "M"}}, {"attributes": {"size": "L"}}]
    )

    [hit] = await search(sm, shop, NO_MATCH, attributes={"material": "bumbac"})

    assert [v.id for v in hit.variants] == variants


async def test_price_and_stock_are_live(sm: Sessionmaker, shop: Shop) -> None:
    _, [variant] = await one_product(sm, shop, [{"price_minor": 5000, "stock": 2}])
    await execute(
        sm,
        "UPDATE product_variants SET price_minor = 4500, stock = 7 WHERE id = :id",
        id=variant,
    )

    [hit] = await search(sm, shop, NO_MATCH)

    assert [(v.price_minor, v.stock) for v in hit.variants] == [(4500, 7)]
    assert await found(sm, shop, max_price_minor=4500) == [hit.product_id]
    assert await found(sm, shop, max_price_minor=4499) == []


# --- grouping (N2, A10) ---------------------------------------------------------------


async def test_grouping_one_hit_per_product_with_its_chunks(
    sm: Sessionmaker, shop: Shop
) -> None:
    a, b = await add_products(sm, shop, [5, 5])
    vectors = ranked_vectors(query_vector(NO_MATCH), 3)
    reviews_chunk, b_chunk, product_chunk = await insert_chunks(
        sm,
        shop.store_id,
        [
            Chunk(a, "Recenzii", vectors[0], "reviews"),
            Chunk(b, "Articol", vectors[1]),
            Chunk(a, "Articol", vectors[2]),
        ],
    )

    hits = await search(sm, shop, NO_MATCH)

    assert ids(hits) == [a, b]
    # A product's score is its best chunk's; its chunks are listed best first.
    assert [h.score for h in hits] == pytest.approx([rrf(1), rrf(2)])
    assert [(c.id, c.source_type, c.chunk_index) for c in hits[0].chunks] == [
        (reviews_chunk, "reviews", 0),
        (product_chunk, "product", 0),
    ]
    assert [c.id for c in hits[1].chunks] == [b_chunk]


async def test_grouping_ties_go_to_the_lower_product_id(
    sm: Sessionmaker, shop: Shop
) -> None:
    # low: full-text 2, vector 1; high: full-text 1, vector 2 → equal scores. high's
    # chunk is inserted first, so a chunk-id tie-break would put high first.
    low, high = await add_products(sm, shop, [5, 5])
    vectors = ranked_vectors(query_vector(WORD), 2)
    await insert_chunks(
        sm,
        shop.store_id,
        [Chunk(high, f"{WORD} {WORD}", vectors[1]), Chunk(low, WORD, vectors[0])],
    )

    hits = await search(sm, shop, WORD)

    assert ids(hits) == [low, high]
    assert hits[0].score == hits[1].score == pytest.approx(rrf(1, 2))


async def test_grouping_at_most_limit(sm: Sessionmaker, shop: Shop) -> None:
    products = await ranked_products(sm, shop, NO_MATCH, [5] * 5)

    assert ids(await search(sm, shop, NO_MATCH, limit=3)) == products[:3]


async def test_grouping_default_limit_is_10(sm: Sessionmaker, shop: Shop) -> None:
    products = await ranked_products(sm, shop, NO_MATCH, [5] * 12)

    assert ids(await search(sm, shop, NO_MATCH)) == products[:10]


async def test_chunks_of_one_product_counted_once_toward_the_limit(
    sm: Sessionmaker, shop: Shop
) -> None:
    a, b, c = await add_products(sm, shop, [5, 5, 5])
    vectors = ranked_vectors(query_vector(NO_MATCH), 5)
    await insert_chunks(
        sm,
        shop.store_id,
        [
            Chunk(a, "Articol", vectors[0]),
            Chunk(a, "Recenzii 1", vectors[1], "reviews", 0),
            Chunk(a, "Recenzii 2", vectors[2], "reviews", 1),
            Chunk(b, "Articol", vectors[3]),
            Chunk(c, "Articol", vectors[4]),
        ],
    )

    hits = await search(sm, shop, NO_MATCH, limit=2)

    assert ids(hits) == [a, b]
    assert len(hits[0].chunks) == 3


# --- output (N5) ----------------------------------------------------------------------


async def test_output_shape(sm: Sessionmaker, shop: Shop) -> None:
    product = await make_product(
        sm,
        shop,
        brand="Nike",
        name="Hanorac",
        description="Hanorac cu glugă. " * 40,
        rating_avg=Decimal("4.30"),
        rating_count=12,
    )
    variant = await make_variant(
        sm, product, "CLO-1", attributes={"size": "M"}, price_minor=24999, stock=5
    )
    [chunk] = await insert_chunks(
        sm, shop.store_id, [Chunk(product, "Articol", query_vector(NO_MATCH))]
    )

    [hit] = await search(sm, shop, NO_MATCH)

    assert set(type(hit).model_fields) == {
        "product_id",
        "name",
        "brand",
        "category_slug",
        "category_name",
        "rating_avg",
        "rating_count",
        "score",
        "chunks",
        "variants",
    }
    dumped = hit.model_dump()
    assert dumped.pop("score") == pytest.approx(rrf(1))
    assert dumped == {
        "product_id": product,
        "name": "Hanorac",
        "brand": "Nike",
        "category_slug": "clothing",
        "category_name": shop.category_name,
        "rating_avg": Decimal("4.30"),
        "rating_count": 12,
        "chunks": [{"id": chunk, "source_type": "product", "chunk_index": 0}],
        "variants": [
            {
                "id": variant,
                "attributes": {"size": "M"},
                "price_minor": 24999,
                "stock": 5,
            }
        ],
    }
    assert isinstance(hit.score, float)


async def test_rating_avg_can_be_null(sm: Sessionmaker, shop: Shop) -> None:
    await one_product(sm, shop, [{}])

    [hit] = await search(sm, shop, NO_MATCH)

    assert (hit.rating_avg, hit.rating_count) == (None, 0)


# --- test 21 (N10): a small catalog indexed through the worker ------------------------


@pytest.fixture
async def catalog(sm: Sessionmaker, shop: Shop) -> dict[str, Any]:
    """Ariel (says "Detergent"), Persil (says only "Detergenți"), a frying pan."""
    laundry_id = await make_category(
        sm, shop.store_id, "laundry-and-cleaning", "Curățenie"
    )
    home_id = await make_category(sm, shop.store_id, "home", "Casă")
    laundry = Shop(shop.store_id, laundry_id, "Curățenie")
    home = Shop(shop.store_id, home_id, "Casă")
    ariel = await make_product(
        sm,
        laundry,
        brand="Ariel",
        name="Detergent lichid Ariel Color",
        description="Detergent lichid pentru rufe colorate.",
        attributes={"volum": "2 l"},
    )
    persil = await make_product(
        sm,
        laundry,
        brand="Persil",
        name="Persil Expert Gel",
        description="Detergenți concentrați pentru haine albe.",
        attributes={"volum": "1 l"},
    )
    pan = await make_product(
        sm,
        home,
        brand="Tefal",
        name="Tigaie antiaderentă",
        description="Tigaie cu diametrul 28 cm, pentru gătit zilnic.",
        attributes={"material": "aluminiu"},
    )
    for product, sku in [(ariel, "LAU-1"), (persil, "LAU-2"), (pan, "HOM-1")]:
        await make_variant(sm, product, sku, attributes={})
        await enqueue_row(sm, "product", product, "create")
    await index_all(sm, StubEmbeddingProvider())
    texts = {
        name: (await chunks(sm, "product", product))[0].text
        for name, product in [("ariel", ariel), ("persil", persil), ("pan", pan)]
    }
    return {"ariel": ariel, "persil": persil, "pan": pan, "texts": texts}


async def fulltext_matches(sm: Sessionmaker, query: str) -> list[int]:
    """The chunks the OR-ed full-text query of `query` matches (plan A9)."""
    found_rows = await rows(
        sm,
        "SELECT source_id FROM kb_chunks WHERE tsv @@ CAST(replace(CAST("
        "plainto_tsquery('romanian_unaccent', :q) AS text), ' & ', ' | ') AS tsquery)"
        " ORDER BY source_id",
        q=query,
    )
    return [row.source_id for row in found_rows]


async def test_21_exact_words_find_ariel_through_the_fulltext_arm(
    sm: Sessionmaker, shop: Shop, catalog: dict[str, Any]
) -> None:
    # The vector arm favours the frying pan; the words put Ariel first anyway.
    stub = StubEmbeddingProvider(aliases={"detergent Ariel": catalog["texts"]["pan"]})

    hits = await search(sm, shop, "detergent Ariel", stub)

    assert ids(hits) == [catalog["ariel"], catalog["persil"], catalog["pan"]]
    assert hits[2].score == pytest.approx(rrf(1))
    assert stub.calls == [["detergent Ariel"]]


async def test_21_a_description_finds_ariel_through_the_vector_arm(
    sm: Sessionmaker, shop: Shop, catalog: dict[str, Any]
) -> None:
    description = "soluție anti pete iarbă tricouri"
    # No word in common with any chunk: the full-text arm is empty.
    assert await fulltext_matches(sm, description) == []
    stub = StubEmbeddingProvider(aliases={description: catalog["texts"]["ariel"]})

    hits = await search(sm, shop, description, stub)

    assert ids(hits)[0] == catalog["ariel"]
    assert hits[0].score == pytest.approx(rrf(1))


@pytest.mark.parametrize("query", ["detergenti", "detergenți", "Detergentul"])
async def test_21_detergenti_finds_detergenti(
    sm: Sessionmaker, shop: Shop, catalog: dict[str, Any], query: str
) -> None:
    # The vector arm favours the frying pan; Persil's text says only "Detergenți".
    assert "Detergenți" in catalog["texts"]["persil"]
    assert "detergent " not in catalog["texts"]["persil"].lower()
    stub = StubEmbeddingProvider(aliases={query: catalog["texts"]["pan"]})

    hits = await search(sm, shop, query, stub)

    # Above the pan (vector rank 1) only with a full-text rank of its own.
    order = ids(hits)
    assert order.index(catalog["persil"]) < order.index(catalog["pan"])
    assert order[-1] == catalog["pan"]
    assert await fulltext_matches(sm, query) == sorted(
        [catalog["ariel"], catalog["persil"]]
    )
