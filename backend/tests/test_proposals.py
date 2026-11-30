"""Order proposals: `create_order_proposal` and `app.orders.proposals` (GH-35;
brief §12.1, §12.2, brief test 9; C-003, C-005, Q-010, PATTERN-002, PATTERN-005,
D-010; A4, A6).

A proposal is built from the conversation's cart and DB values only: each line's
`unit_price_minor`, `variant_version` and `stock_at_proposal`; the totals from the
pricing module; a snapshot of the chosen address; the chosen card; `expires_at` =
the creation second + 5 minutes; status PROPOSED. `summary_text` is the fixed
Romanian template (items, quantities, total, card, address; A4) and
`proposal_hash` the SHA-256 of the RFC 8785 JSON of the snapshot (C-005), which
the server can recompute from the database. The tool result never holds the hash.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text

from app.agent.tools import ToolContext
from app.models import OrderProposal
from app.orders.canonical import canonical_json, proposal_hash
from app.orders.proposals import (
    PROPOSAL_TTL,
    expire_if_due,
    is_confirmable,
    recompute_hash,
)
from tests.checkout_data import (
    Buyer,
    Sessionmaker,
    add_address,
    add_card,
    call,
    context_for,
    data_of,
    error_code,
    make_buyer,
)
from tests.indexing_data import execute, rows, scalar
from tests.tool_data import Catalog, make_catalog, make_customer

SUMMARY = (
    "Comanda ta: 2 bucăți Hanorac Nike (S, negru); 1 bucată Lampă de birou (negru)."
    " Total: 649,98 lei. Plata cu cardul Visa care se termină în 4242."
    " Livrare la Ana Popescu, Str. Lalelelor 5, Cluj-Napoca, județul Cluj, 400001."
    " Confirmi comanda?"
)
ADDRESS_SNAPSHOT = {
    "label": "Acasă",
    "full_name": "Ana Popescu",
    "phone": "+40712345678",
    "street": "Str. Lalelelor 5",
    "city": "Cluj-Napoca",
    "county": "Cluj",
    "postal_code": "400001",
}


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def catalog(sm: Sessionmaker) -> Catalog:
    return await make_catalog(sm)


@pytest.fixture
async def buyer(sm: Sessionmaker, catalog: Catalog) -> Buyer:
    return await make_buyer(sm, await make_customer(sm))


@pytest.fixture
async def ctx(sm: Sessionmaker, buyer: Buyer) -> ToolContext:
    return await context_for(sm, buyer.user_id, buyer.conversation_id)


async def fill_cart(ctx: ToolContext, c: Catalog) -> None:
    await call(ctx, "add_to_cart", variant_id=c.hoodie_s_black, quantity=2)
    await call(ctx, "add_to_cart", variant_id=c.lamp_black, quantity=1)


async def propose(ctx: ToolContext, buyer: Buyer) -> dict[str, Any]:
    result = await call(
        ctx,
        "create_order_proposal",
        address_id=buyer.address_id,
        payment_method_id=buyer.card_id,
    )
    data: dict[str, Any] = data_of(result, "order_proposal")
    return data


async def proposal_row(sm: Sessionmaker, proposal_id: int) -> Any:
    [row] = await rows(
        sm, "SELECT * FROM order_proposals WHERE id = :id", id=proposal_id
    )
    return row


async def load(sm: Sessionmaker, proposal_id: int) -> OrderProposal:
    async with sm() as session:
        proposal = await session.get(OrderProposal, proposal_id)
        assert proposal is not None
        session.expunge(proposal)
        return proposal


def z(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- the proposal row and its items (§12.2) -----------------------------------------


async def test_proposal_snapshot(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    await execute(
        sm,
        "UPDATE product_variants SET version = 7 WHERE id = :v",
        v=catalog.hoodie_s_black,
    )
    await fill_cart(ctx, catalog)
    before = datetime.now(UTC).replace(microsecond=0)

    data = await propose(ctx, buyer)

    row = await proposal_row(sm, data["id"])
    assert row.user_id == buyer.user_id
    assert row.conversation_id == buyer.conversation_id
    assert (row.kind, row.status, row.ambiguous_count) == ("order", "PROPOSED", 0)
    assert (row.subtotal_minor, row.shipping_minor, row.total_minor) == (
        64998,
        0,
        64998,
    )
    assert row.payment_method_id == buyer.card_id
    assert row.address_snapshot == ADDRESS_SNAPSHOT
    assert row.summary_text == SUMMARY
    assert row.created_at.microsecond == 0
    assert before <= row.created_at <= datetime.now(UTC)
    assert row.expires_at - row.created_at == timedelta(minutes=5)
    items = await rows(
        sm,
        "SELECT variant_id, quantity, unit_price_minor, variant_version,"
        " stock_at_proposal FROM proposal_items WHERE proposal_id = :p"
        " ORDER BY variant_id",
        p=data["id"],
    )
    assert sorted(tuple(i) for i in items) == sorted(
        [
            (catalog.hoodie_s_black, 2, 24999, 7, 5),
            (catalog.lamp_black, 1, 15000, 1, 2),
        ]
    )


def test_ttl() -> None:
    assert PROPOSAL_TTL == timedelta(minutes=5)


async def test_summary_is_the_fixed_template(
    ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    await fill_cart(ctx, catalog)

    data = await propose(ctx, buyer)

    assert data["summary_text"] == SUMMARY


async def test_summary_shipping_and_card_brand(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    """Below 200 lei the total holds the shipping; the brand is capitalized."""
    card = await add_card(
        sm, buyer.user_id, brand="mastercard", last4="5555", is_primary=False
    )
    address = await add_address(
        sm,
        buyer.user_id,
        is_default=False,
        full_name="Ion Ionescu",
        street="Bd. Eroilor 10",
        city="Brașov",
        county="Brașov",
        postal_code="500007",
    )
    await call(ctx, "add_to_cart", variant_id=catalog.tee_l_white, quantity=1)

    data = data_of(
        await call(
            ctx, "create_order_proposal", address_id=address, payment_method_id=card
        ),
        "order_proposal",
    )

    assert data["summary_text"] == (
        "Comanda ta: 1 bucată Tricou Adidas (L, alb). Total: 119,98 lei."
        " Plata cu cardul Mastercard care se termină în 5555."
        " Livrare la Ion Ionescu, Bd. Eroilor 10, Brașov, județul Brașov, 500007."
        " Confirmi comanda?"
    )
    assert (data["subtotal_minor"], data["shipping_minor"], data["total_minor"]) == (
        9999,
        1999,
        11998,
    )


async def test_tool_result(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    await fill_cart(ctx, catalog)

    data = await propose(ctx, buyer)

    row = await proposal_row(sm, data["id"])
    assert data == {
        "id": row.id,
        "status": "PROPOSED",
        "lines": [
            {
                "variant_id": catalog.hoodie_s_black,
                "product_id": catalog.hoodie,
                "name": "Hanorac Nike",
                "brand": "Nike",
                "attributes": {"size": "S", "color": "negru"},
                "quantity": 2,
                "unit_price_minor": 24999,
                "line_total_minor": 49998,
            },
            {
                "variant_id": catalog.lamp_black,
                "product_id": catalog.lamp,
                "name": "Lampă de birou",
                "brand": "Philips",
                "attributes": {"color": "negru"},
                "quantity": 1,
                "unit_price_minor": 15000,
                "line_total_minor": 15000,
            },
        ],
        "subtotal_minor": 64998,
        "shipping_minor": 0,
        "total_minor": 64998,
        "address": ADDRESS_SNAPSHOT,
        "payment_method": {"id": buyer.card_id, "brand": "visa", "last4": "4242"},
        "summary_text": SUMMARY,
        "expires_at": z(row.expires_at),
    }
    assert row.proposal_hash not in json.dumps(data)


async def test_the_cart_stays(ctx: ToolContext, catalog: Catalog, buyer: Buyer) -> None:
    """A6: nothing else changes; the cart is still there for a new proposal."""
    await fill_cart(ctx, catalog)
    first = await propose(ctx, buyer)

    second = await propose(ctx, buyer)

    assert second["id"] != first["id"]
    view = data_of(await call(ctx, "view_cart"), "cart")
    assert len(view["lines"]) == 2


# --- the hash (C-005, Q-010) --------------------------------------------------------


async def test_hash_of_the_canonical_snapshot(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    await fill_cart(ctx, catalog)

    data = await propose(ctx, buyer)

    row = await proposal_row(sm, data["id"])
    first, second = sorted([catalog.hoodie_s_black, catalog.lamp_black])
    prices = {catalog.hoodie_s_black: (2, 24999), catalog.lamp_black: (1, 15000)}
    snapshot = {
        "items": [
            {
                "variant_id": str(v),
                "quantity": prices[v][0],
                "unit_price_minor": prices[v][1],
            }
            for v in (first, second)
        ],
        "subtotal_minor": 64998,
        "shipping_minor": 0,
        "total_minor": 64998,
        "payment_method_id": str(buyer.card_id),
        "address": ADDRESS_SNAPSHOT,
        "expires_at": z(row.expires_at),
    }
    expected = hashlib.sha256(canonical_json(snapshot).encode("utf-8")).hexdigest()
    assert row.proposal_hash == expected
    assert row.proposal_hash == proposal_hash(snapshot)
    async with sm() as session:
        assert await recompute_hash(session, row.id) == expected


async def test_recompute_sees_any_change(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    await fill_cart(ctx, catalog)
    data = await propose(ctx, buyer)
    stored = (await proposal_row(sm, data["id"])).proposal_hash
    changes = [
        "UPDATE proposal_items SET quantity = 3 WHERE proposal_id = :p"
        " AND variant_id = :v",
        "UPDATE proposal_items SET unit_price_minor = 24998 WHERE proposal_id = :p"
        " AND variant_id = :v",
        "UPDATE order_proposals SET total_minor = 64999 WHERE id = :p",
        "UPDATE order_proposals SET subtotal_minor = 64999 WHERE id = :p",
        "UPDATE order_proposals SET shipping_minor = 1 WHERE id = :p",
        "UPDATE order_proposals SET expires_at = expires_at + interval '1 second'"
        " WHERE id = :p",
        "UPDATE order_proposals SET address_snapshot = jsonb_set(address_snapshot,"
        " '{postal_code}', '\"400002\"') WHERE id = :p",
        "UPDATE order_proposals SET payment_method_id = NULL WHERE id = :p",
    ]
    for change in changes:
        async with sm() as session:
            await session.execute(
                text(change), {"p": data["id"], "v": catalog.lamp_black}
            )
            assert await recompute_hash(session, data["id"]) != stored, change
            await session.rollback()

    async with sm() as session:
        assert await recompute_hash(session, data["id"]) == stored


# --- refusals ------------------------------------------------------------------------


async def test_empty_cart(ctx: ToolContext, buyer: Buyer) -> None:
    result = await call(
        ctx,
        "create_order_proposal",
        address_id=buyer.address_id,
        payment_method_id=buyer.card_id,
    )

    assert error_code(result) == "cart_empty"


async def test_stock_dropped_since_the_cart(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    await fill_cart(ctx, catalog)
    await execute(
        sm,
        "UPDATE product_variants SET stock = 1 WHERE id = :v",
        v=catalog.hoodie_s_black,
    )

    result = await call(
        ctx,
        "create_order_proposal",
        address_id=buyer.address_id,
        payment_method_id=buyer.card_id,
    )

    assert error_code(result) == "insufficient_stock"
    assert await scalar(sm, "SELECT count(*) FROM order_proposals") == 0


@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        ({"address_id": 9_000_000_000}, "address_not_found"),
        ({"payment_method_id": 9_000_000_000}, "payment_method_not_found"),
    ],
)
async def test_unknown_address_or_card(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    arguments: dict[str, int],
    code: str,
) -> None:
    await fill_cart(ctx, catalog)
    values = {
        "address_id": buyer.address_id,
        "payment_method_id": buyer.card_id,
        **arguments,
    }

    assert error_code(await call(ctx, "create_order_proposal", **values)) == code
    assert await scalar(sm, "SELECT count(*) FROM order_proposals") == 0


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("create_order_proposal", {"total_minor": 1}),
        ("create_order_proposal", {"price_minor": 1}),
        ("create_order_proposal", {"summary_text": "Comanda ta: nimic."}),
        ("add_to_cart", {"price_minor": 1}),
        ("update_cart_item", {"unit_price_minor": 1}),
    ],
)
async def test_tools_never_accept_a_price(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    name: str,
    arguments: dict[str, Any],
) -> None:
    """PATTERN-002: an amount from the model is an invalid argument."""
    base: dict[str, Any] = {
        "create_order_proposal": {
            "address_id": buyer.address_id,
            "payment_method_id": buyer.card_id,
        },
        "add_to_cart": {"variant_id": catalog.lamp_black, "quantity": 1},
        "update_cart_item": {"variant_id": catalog.lamp_black, "quantity": 1},
    }[name]
    await call(ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=1)

    result = await call(ctx, name, **base, **arguments)

    assert error_code(result) == "invalid_arguments"
    assert await scalar(sm, "SELECT count(*) FROM order_proposals") == 0


# --- brief test 9: expiry -----------------------------------------------------------


async def test_expired_after_five_minutes(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    await fill_cart(ctx, catalog)
    data = await propose(ctx, buyer)
    proposal = await load(sm, data["id"])
    created = proposal.created_at

    assert is_confirmable(proposal, created)
    assert is_confirmable(proposal, created + timedelta(minutes=5, seconds=-1))
    assert not is_confirmable(proposal, created + timedelta(minutes=5))
    assert not is_confirmable(proposal, created + timedelta(minutes=6))

    async with sm() as session, session.begin():
        row = await session.get(OrderProposal, data["id"], with_for_update=True)
        assert row is not None
        assert not await expire_if_due(session, row, created + timedelta(minutes=4))
    assert (await proposal_row(sm, data["id"])).status == "PROPOSED"

    async with sm() as session, session.begin():
        row = await session.get(OrderProposal, data["id"], with_for_update=True)
        assert row is not None
        assert await expire_if_due(session, row, created + timedelta(minutes=5))
    expired = await load(sm, data["id"])
    assert expired.status == "EXPIRED"
    # Once expired, it cannot be confirmed, whatever the clock says.
    assert not is_confirmable(expired, created)


@pytest.mark.parametrize(
    "status", ["CANCELLED", "INVALIDATED", "EXPIRED", "PLACING", "PLACED"]
)
async def test_closed_states_are_not_confirmable(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer, status: str
) -> None:
    await fill_cart(ctx, catalog)
    data = await propose(ctx, buyer)
    await execute(
        sm,
        "UPDATE order_proposals SET status = :s WHERE id = :p",
        s=status,
        p=data["id"],
    )
    proposal = await load(sm, data["id"])

    assert not is_confirmable(proposal, proposal.created_at)
    async with sm() as session, session.begin():
        row = await session.get(OrderProposal, data["id"])
        assert row is not None
        assert not await expire_if_due(
            session, row, proposal.created_at + timedelta(hours=1)
        )
    assert (await proposal_row(sm, data["id"])).status == status


@pytest.mark.parametrize(
    "status", ["PROPOSED", "SCREEN_FALLBACK", "AWAITING_BIOMETRIC"]
)
async def test_open_states_are_confirmable(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer, status: str
) -> None:
    await fill_cart(ctx, catalog)
    data = await propose(ctx, buyer)
    await execute(
        sm,
        "UPDATE order_proposals SET status = :s WHERE id = :p",
        s=status,
        p=data["id"],
    )
    proposal = await load(sm, data["id"])

    assert is_confirmable(proposal, proposal.created_at)
