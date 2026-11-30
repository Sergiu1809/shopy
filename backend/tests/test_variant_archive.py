"""Q-017 as answered at GH-35 gate B: deletes of variants a proposal references.

- `DELETE /admin/products/{id}/variants/{variant_id}` on a variant that a proposal
  references sets `archived_at` (the row stays for the proposal's history) and
  removes its cart lines; otherwise it hard-deletes as before. Either way the
  product's version goes up and the product is enqueued (its chunk lists variants).
- An archived variant is hidden everywhere but the proposal history: admin reads and
  writes (404), `GET /products/{id}`, product cards, `search_products`,
  `get_product`, the cart tools and the worker's product chunk.
- `DELETE /admin/products/{id}` when any of its variants is referenced by a proposal
  is a 409 `product_referenced`; nothing is deleted.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.products import product_cards
from app.models import Category, Product, ProductVariant, Store
from tests.checkout_data import (
    Sessionmaker,
    call,
    context_for,
    data_of,
    error_code,
    make_buyer,
)
from tests.conftest import assert_error
from tests.indexing_data import ENV, chunks, enqueue_row, execute
from tests.stubs import StubEmbeddingProvider
from tests.tool_data import QUERY, Catalog, make_catalog, make_customer
from worker.process import IndexingConfig, Outcome, process_next

VARIANT_NOT_FOUND = "Variant not found."


# --- admin routes (HTTP, rolled-back session) ----------------------------------------


async def _id(session: AsyncSession, model: Any, **values: Any) -> int:
    result = await session.execute(insert(model).values(**values).returning(model.id))
    return int(result.scalar_one())


async def value(session: AsyncSession, sql: str, **params: Any) -> Any:
    return (await session.execute(text(sql), params)).scalar_one()


@pytest.fixture
async def admin(
    make_user: Callable[..., Any], auth_header: Callable[..., dict[str, str]]
) -> dict[str, str]:
    user = await make_user(email="admin@example.ro", role="admin")
    return auth_header(user)


@pytest.fixture
async def shop(session: AsyncSession, make_user: Callable[..., Any]) -> dict[str, int]:
    """A product with two variants, a customer with a conversation and a cart."""
    customer = await make_user(email="ana@example.ro")
    store = await _id(session, Store, name="Shopy", currency="RON")
    category = await _id(
        session, Category, store_id=store, name="Îmbrăcăminte", slug="clothing"
    )
    product = await _id(
        session,
        Product,
        store_id=store,
        category_id=category,
        brand="Nike",
        name="Hanorac",
        description="Hanorac cu glugă.",
    )
    variants = [
        await _id(
            session,
            ProductVariant,
            product_id=product,
            sku=f"SKU-{secrets.token_hex(4)}",
            attributes={"size": size},
            price_minor=24999,
            stock=5,
        )
        for size in ("M", "L")
    ]
    conversation = await value(
        session,
        "INSERT INTO conversations (user_id, channel) VALUES (:u, 'text') RETURNING id",
        u=customer.id,
    )
    cart = await value(
        session,
        "INSERT INTO carts (user_id, conversation_id) VALUES (:u, :c) RETURNING id",
        u=customer.id,
        c=conversation,
    )
    await session.commit()
    return {
        "user": customer.id,
        "product": product,
        "proposed": variants[0],
        "other": variants[1],
        "conversation": conversation,
        "cart": cart,
    }


async def reference(session: AsyncSession, shop: dict[str, int], variant: int) -> None:
    """A proposal holding `variant`, and a cart line of it."""
    proposal = await value(
        session,
        "INSERT INTO order_proposals (user_id, conversation_id, kind, status,"
        " address_snapshot, subtotal_minor, shipping_minor, total_minor,"
        " summary_text, proposal_hash, expires_at) VALUES (:u, :c, 'order',"
        " 'PROPOSED', '{}', 24999, 0, 24999, 'Rezumat', :h, now()) RETURNING id",
        u=shop["user"],
        c=shop["conversation"],
        h="b" * 64,
    )
    await session.execute(
        text(
            "INSERT INTO proposal_items (proposal_id, variant_id, quantity,"
            " unit_price_minor, variant_version, stock_at_proposal)"
            " VALUES (:p, :v, 1, 24999, 1, 5)"
        ),
        {"p": proposal, "v": variant},
    )
    await session.execute(
        text(
            "INSERT INTO cart_items (cart_id, variant_id, quantity) VALUES (:c, :v, 1)"
        ),
        {"c": shop["cart"], "v": variant},
    )
    await session.commit()


async def test_referenced_variant_is_archived(
    client: AsyncClient,
    session: AsyncSession,
    shop: dict[str, int],
    admin: dict[str, str],
) -> None:
    await reference(session, shop, shop["proposed"])
    product, variant = shop["product"], shop["proposed"]
    outbox_before = await value(
        session, "SELECT coalesce(max(id), 0) FROM reindex_outbox"
    )

    response = await client.delete(
        f"/admin/products/{product}/variants/{variant}", headers=admin
    )

    assert response.status_code == 204, response.text
    assert (
        await value(
            session,
            "SELECT archived_at IS NOT NULL FROM product_variants WHERE id = :v",
            v=variant,
        )
        is True
    )
    assert await value(session, "SELECT count(*) FROM cart_items") == 0
    assert await value(session, "SELECT count(*) FROM proposal_items") == 1
    assert (
        await value(session, "SELECT version FROM products WHERE id = :p", p=product)
        == 2
    )
    queued = await session.execute(
        text(
            "SELECT source_type, source_id, reason FROM reindex_outbox"
            " WHERE id > :after"
        ),
        {"after": outbox_before},
    )
    assert [tuple(r) for r in queued] == [("product", product, "update")]


async def test_archived_variant_is_hidden_from_admin(
    client: AsyncClient,
    session: AsyncSession,
    shop: dict[str, int],
    admin: dict[str, str],
) -> None:
    await reference(session, shop, shop["proposed"])
    product, variant = shop["product"], shop["proposed"]
    path = f"/admin/products/{product}/variants/{variant}"
    await client.delete(path, headers=admin)

    listed = await client.get(f"/admin/products/{product}/variants", headers=admin)
    detail = (await client.get(f"/admin/products/{product}", headers=admin)).json()

    assert [v["id"] for v in listed.json()] == [shop["other"]]
    assert [v["id"] for v in detail["variants"]] == [shop["other"]]
    for response in (
        await client.patch(path, json={"stock": 3}, headers=admin),
        await client.delete(path, headers=admin),
    ):
        error = assert_error(response, 404, "not_found")
        assert error["message"] == VARIANT_NOT_FOUND


async def test_unreferenced_variant_is_still_deleted(
    client: AsyncClient,
    session: AsyncSession,
    shop: dict[str, int],
    admin: dict[str, str],
) -> None:
    await reference(session, shop, shop["proposed"])

    response = await client.delete(
        f"/admin/products/{shop['product']}/variants/{shop['other']}", headers=admin
    )

    assert response.status_code == 204, response.text
    assert (
        await value(
            session,
            "SELECT count(*) FROM product_variants WHERE id = :v",
            v=shop["other"],
        )
        == 0
    )


@pytest.mark.parametrize("archived", [False, True])
async def test_product_with_a_referenced_variant_is_409(
    client: AsyncClient,
    session: AsyncSession,
    shop: dict[str, int],
    admin: dict[str, str],
    archived: bool,
) -> None:
    await reference(session, shop, shop["proposed"])
    product = shop["product"]
    if archived:
        await client.delete(
            f"/admin/products/{product}/variants/{shop['proposed']}", headers=admin
        )

    response = await client.delete(f"/admin/products/{product}", headers=admin)

    error = assert_error(response, 409, "product_referenced")
    assert "proposal" in error["message"].lower()
    assert (
        await value(session, "SELECT count(*) FROM products WHERE id = :p", p=product)
        == 1
    )
    assert (
        await value(
            session,
            "SELECT count(*) FROM product_variants WHERE product_id = :p",
            p=product,
        )
        == 2
    )


async def test_product_without_references_is_deleted(
    client: AsyncClient,
    session: AsyncSession,
    shop: dict[str, int],
    admin: dict[str, str],
) -> None:
    await session.execute(
        text(
            "INSERT INTO cart_items (cart_id, variant_id, quantity) VALUES (:c, :v, 1)"
        ),
        {"c": shop["cart"], "v": shop["proposed"]},
    )
    await session.commit()

    response = await client.delete(f"/admin/products/{shop['product']}", headers=admin)

    assert response.status_code == 204, response.text
    assert await value(session, "SELECT count(*) FROM cart_items") == 0


# --- read paths (committed database) -------------------------------------------------


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def catalog(sm: Sessionmaker) -> Catalog:
    c = await make_catalog(sm)
    await execute(
        sm,
        "UPDATE product_variants SET archived_at = now() WHERE id = :v",
        v=c.hoodie_s_black,
    )
    return c


async def test_hidden_from_the_read_tools(sm: Sessionmaker, catalog: Catalog) -> None:
    buyer = await make_buyer(sm, await make_customer(sm))
    ctx = await context_for(sm, buyer.user_id, buyer.conversation_id)
    expected = [catalog.hoodie_m_black, catalog.hoodie_m_white]

    found = data_of(await call(ctx, "search_products", query=QUERY), "product")
    product = data_of(
        await call(ctx, "get_product", product_id=catalog.hoodie), "product"
    )
    added = await call(
        ctx, "add_to_cart", variant_id=catalog.hoodie_s_black, quantity=1
    )

    [hoodie] = [p for p in found["products"] if p["id"] == catalog.hoodie]
    assert [v["id"] for v in hoodie["variants"]] == expected
    assert [v["id"] for v in product["variants"]] == expected
    assert error_code(added) == "not_found"


async def test_search_filters_ignore_archived_variants(
    sm: Sessionmaker, catalog: Catalog
) -> None:
    """Only S/negru had stock 5 and size S: a size-S search finds no hoodie now."""
    buyer = await make_buyer(sm, await make_customer(sm))
    ctx = await context_for(sm, buyer.user_id, buyer.conversation_id)

    found = data_of(
        await call(ctx, "search_products", query=QUERY, filters={"size": "S"}),
        "product",
    )

    assert catalog.hoodie not in [p["id"] for p in found["products"]]


async def test_hidden_from_product_cards(sm: Sessionmaker, catalog: Catalog) -> None:
    async with sm() as db:
        [card] = await product_cards(db, catalog.shop.store_id, [catalog.hoodie])

    assert [v.id for v in card.variants] == [
        catalog.hoodie_m_black,
        catalog.hoodie_m_white,
    ]


async def test_hidden_from_the_product_chunk(
    sm: Sessionmaker, catalog: Catalog
) -> None:
    await enqueue_row(sm, "product", catalog.hoodie, "update")

    outcome = await process_next(
        sm, StubEmbeddingProvider(), IndexingConfig.from_env(ENV)
    )

    assert outcome is Outcome.DONE
    [chunk] = await chunks(sm, "product", catalog.hoodie)
    assert chunk.text.endswith("Variante: color: negru, alb; size: M")
