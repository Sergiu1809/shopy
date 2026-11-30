"""Migration 0007: carts, cart_items, order_proposals, proposal_items and
`product_variants.archived_at` (GH-35; brief §7, §12.1, §12.2; Q-017).

One cart per conversation; a cart line's quantity is positive and one per variant;
a proposal's status is one of the §12.1 states, its kind `order` or `cancellation`,
its money columns non-negative and its hash 64 lowercase hex digits; a variant a
proposal references cannot be deleted (archived instead, Q-017), while cart lines go
with their variant. The migration round-trips to 0006.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category, Product, ProductVariant, Store
from tests.conftest import alembic_config, fetch

STATES = [
    "PROPOSED",
    "AWAITING_BIOMETRIC",
    "SCREEN_FALLBACK",
    "CANCELLED",
    "INVALIDATED",
    "EXPIRED",
    "PLACING",
    "PLACED",
    "PAYMENT_FAILED",
]
HASH = "a" * 64


async def _id(session: AsyncSession, model: Any, **values: Any) -> int:
    result = await session.execute(insert(model).values(**values).returning(model.id))
    return int(result.scalar_one())


async def scalar(session: AsyncSession, sql: str, **params: Any) -> Any:
    return (await session.execute(text(sql), params)).scalar_one()


async def setup(session: AsyncSession, make_user: Callable[..., Any]) -> dict[str, int]:
    user = await make_user()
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
        description="Hanorac.",
    )
    variant = await _id(
        session,
        ProductVariant,
        product_id=product,
        sku="SKU-1",
        price_minor=24999,
        stock=5,
    )
    conversation = await scalar(
        session,
        "INSERT INTO conversations (user_id, channel) VALUES (:u, 'text') RETURNING id",
        u=user.id,
    )
    return {
        "user": user.id,
        "product": product,
        "variant": variant,
        "conversation": conversation,
    }


async def add_cart(session: AsyncSession, ids: dict[str, int]) -> int:
    return int(
        await scalar(
            session,
            "INSERT INTO carts (user_id, conversation_id) VALUES (:u, :c) RETURNING id",
            u=ids["user"],
            c=ids["conversation"],
        )
    )


async def add_proposal(
    session: AsyncSession, ids: dict[str, int], **overrides: Any
) -> int:
    values: dict[str, Any] = {
        "u": ids["user"],
        "c": ids["conversation"],
        "kind": "order",
        "status": "PROPOSED",
        "sub": 24999,
        "ship": 0,
        "total": 24999,
        "hash": HASH,
        "amb": 0,
        **overrides,
    }
    return int(
        await scalar(
            session,
            "INSERT INTO order_proposals (user_id, conversation_id, kind, status,"
            " address_snapshot, subtotal_minor, shipping_minor, total_minor,"
            " summary_text, proposal_hash, ambiguous_count, expires_at)"
            " VALUES (:u, :c, :kind, :status, '{}', :sub, :ship, :total, 'Rezumat',"
            " :hash, :amb, now() + interval '5 minutes') RETURNING id",
            **values,
        )
    )


async def add_item(session: AsyncSession, proposal: int, variant: int) -> None:
    await session.execute(
        text(
            "INSERT INTO proposal_items (proposal_id, variant_id, quantity,"
            " unit_price_minor, variant_version, stock_at_proposal)"
            " VALUES (:p, :v, 1, 24999, 1, 5)"
        ),
        {"p": proposal, "v": variant},
    )


async def test_one_cart_per_conversation(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)
    await add_cart(session, ids)

    with pytest.raises(IntegrityError, match="uq_carts_conversation_id"):
        async with session.begin_nested():
            await add_cart(session, ids)


@pytest.mark.parametrize("quantity", [0, -1])
async def test_cart_quantity_is_positive(
    session: AsyncSession, make_user: Callable[..., Any], quantity: int
) -> None:
    ids = await setup(session, make_user)
    cart = await add_cart(session, ids)

    with pytest.raises(IntegrityError, match="ck_cart_items_quantity_positive"):
        async with session.begin_nested():
            await session.execute(
                text(
                    "INSERT INTO cart_items (cart_id, variant_id, quantity)"
                    " VALUES (:c, :v, :q)"
                ),
                {"c": cart, "v": ids["variant"], "q": quantity},
            )


async def test_one_cart_line_per_variant(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)
    cart = await add_cart(session, ids)
    line = text(
        "INSERT INTO cart_items (cart_id, variant_id, quantity) VALUES (:c, :v, 1)"
    )
    await session.execute(line, {"c": cart, "v": ids["variant"]})

    with pytest.raises(IntegrityError, match="uq_cart_items_cart_id"):
        async with session.begin_nested():
            await session.execute(line, {"c": cart, "v": ids["variant"]})


@pytest.mark.parametrize("status", STATES)
async def test_every_state_is_allowed(
    session: AsyncSession, make_user: Callable[..., Any], status: str
) -> None:
    ids = await setup(session, make_user)

    await add_proposal(session, ids, status=status)


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"status": "CART"}, "ck_order_proposals_status"),
        ({"status": "proposed"}, "ck_order_proposals_status"),
        ({"kind": "refund"}, "ck_order_proposals_kind"),
        ({"sub": -1}, "ck_order_proposals_subtotal_minor_non_negative"),
        ({"ship": -1}, "ck_order_proposals_shipping_minor_non_negative"),
        ({"total": -1}, "ck_order_proposals_total_minor_non_negative"),
        ({"amb": -1}, "ck_order_proposals_ambiguous_count_non_negative"),
        ({"hash": "A" * 64}, "ck_order_proposals_proposal_hash"),
        ({"hash": "a" * 63}, "ck_order_proposals_proposal_hash"),
    ],
)
async def test_proposal_checks(
    session: AsyncSession,
    make_user: Callable[..., Any],
    overrides: dict[str, Any],
    constraint: str,
) -> None:
    ids = await setup(session, make_user)

    with pytest.raises(IntegrityError, match=constraint):
        async with session.begin_nested():
            await add_proposal(session, ids, **overrides)


async def test_proposal_defaults(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)
    proposal = await scalar(
        session,
        "INSERT INTO order_proposals (user_id, conversation_id, kind, status,"
        " address_snapshot, subtotal_minor, shipping_minor, total_minor,"
        " summary_text, proposal_hash, expires_at) VALUES (:u, :c, 'order',"
        " 'PROPOSED', '{}', 0, 0, 0, 'x', :h, now()) RETURNING id",
        u=ids["user"],
        c=ids["conversation"],
        h=HASH,
    )

    row = (
        await session.execute(
            text(
                "SELECT ambiguous_count, created_at, payment_method_id"
                " FROM order_proposals WHERE id = :id"
            ),
            {"id": proposal},
        )
    ).one()
    assert row.ambiguous_count == 0
    assert row.created_at is not None
    assert row.payment_method_id is None


async def test_proposal_item_checks(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)
    proposal = await add_proposal(session, ids)
    await add_item(session, proposal, ids["variant"])

    with pytest.raises(IntegrityError, match="uq_proposal_items_proposal_id"):
        async with session.begin_nested():
            await add_item(session, proposal, ids["variant"])
    for column, constraint in [
        ("quantity", "ck_proposal_items_quantity_positive"),
        ("unit_price_minor", "ck_proposal_items_unit_price_minor_non_negative"),
        ("stock_at_proposal", "ck_proposal_items_stock_at_proposal_non_negative"),
    ]:
        values = {"quantity": 1, "unit_price_minor": 1, "stock_at_proposal": 1}
        values[column] = -1
        with pytest.raises(IntegrityError, match=constraint):
            async with session.begin_nested():
                await session.execute(
                    text(
                        "INSERT INTO proposal_items (proposal_id, variant_id,"
                        " quantity, unit_price_minor, variant_version,"
                        " stock_at_proposal) VALUES (:p, :v, :quantity,"
                        " :unit_price_minor, 1, :stock_at_proposal)"
                    ),
                    {"p": proposal, "v": ids["variant"], **values},
                )


async def test_referenced_variant_cannot_be_deleted(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    """Q-017: a proposal keeps its variant; the admin archives it instead."""
    ids = await setup(session, make_user)
    proposal = await add_proposal(session, ids)
    await add_item(session, proposal, ids["variant"])

    with pytest.raises(
        IntegrityError, match="fk_proposal_items_variant_id_product_variants"
    ):
        async with session.begin_nested():
            await session.execute(
                text("DELETE FROM product_variants WHERE id = :v"),
                {"v": ids["variant"]},
            )


async def test_cart_lines_go_with_their_variant(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)
    cart = await add_cart(session, ids)
    await session.execute(
        text(
            "INSERT INTO cart_items (cart_id, variant_id, quantity) VALUES (:c, :v, 2)"
        ),
        {"c": cart, "v": ids["variant"]},
    )

    await session.execute(
        text("DELETE FROM product_variants WHERE id = :v"), {"v": ids["variant"]}
    )

    assert await scalar(session, "SELECT count(*) FROM cart_items") == 0


async def test_deleted_card_leaves_the_proposal(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)
    card = await scalar(
        session,
        "INSERT INTO payment_methods (user_id, stripe_payment_method_id, brand,"
        " last4, exp_month, exp_year) VALUES (:u, 'pm_x', 'visa', '4242', 12, 2030)"
        " RETURNING id",
        u=ids["user"],
    )
    proposal = await add_proposal(session, ids)
    await session.execute(
        text("UPDATE order_proposals SET payment_method_id = :c WHERE id = :p"),
        {"c": card, "p": proposal},
    )

    await session.execute(
        text("DELETE FROM payment_methods WHERE id = :c"), {"c": card}
    )

    assert (
        await scalar(
            session,
            "SELECT payment_method_id FROM order_proposals WHERE id = :p",
            p=proposal,
        )
        is None
    )


async def test_variant_archived_at_defaults_to_null(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)

    assert (
        await scalar(
            session,
            "SELECT archived_at FROM product_variants WHERE id = :v",
            v=ids["variant"],
        )
        is None
    )


def test_round_trip_0006(fresh_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", fresh_db_url)
    command.upgrade(alembic_config(), "0007")
    command.downgrade(alembic_config(), "0006")

    tables = {
        r.table_name
        for r in fetch(
            fresh_db_url,
            "SELECT table_name FROM information_schema.tables"
            " WHERE table_schema = 'public'",
        )
    }
    assert tables.isdisjoint(
        {"carts", "cart_items", "order_proposals", "proposal_items"}
    )
    assert "webauthn_challenges" in tables
    columns = {
        r.column_name
        for r in fetch(
            fresh_db_url,
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'product_variants'",
        )
    }
    assert "archived_at" not in columns
    command.upgrade(alembic_config(), "0007")
