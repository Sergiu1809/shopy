"""Brief test 16 for carts and proposals (GH-35; brief §10.6; PATTERN-002, D-010).

Every cart and proposal tool is scoped to the caller and the caller's own
conversation, both from the server-built `ToolContext`: a customer never reads or
changes another customer's cart, and never proposes with another customer's address
or card.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.checkout_data import (
    Buyer,
    Sessionmaker,
    call,
    context_for,
    data_of,
    error_code,
    make_buyer,
)
from tests.indexing_data import rows, scalar
from tests.llm_data import make_conversation
from tests.tool_data import Catalog, make_catalog, make_customer


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def catalog(sm: Sessionmaker) -> Catalog:
    return await make_catalog(sm)


@pytest.fixture
async def ana(sm: Sessionmaker, catalog: Catalog) -> Buyer:
    return await make_buyer(sm, await make_customer(sm, "ana@example.ro"))


@pytest.fixture
async def ion(sm: Sessionmaker, catalog: Catalog) -> Buyer:
    return await make_buyer(sm, await make_customer(sm, "ion@example.ro"))


async def cart_lines(sm: Sessionmaker) -> list[Any]:
    return await rows(
        sm,
        "SELECT c.user_id, c.conversation_id, i.variant_id, i.quantity"
        " FROM cart_items i JOIN carts c ON c.id = i.cart_id ORDER BY i.id",
    )


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("add_to_cart", {"quantity": 1}),
        ("update_cart_item", {"quantity": 1}),
        ("remove_from_cart", {}),
        ("view_cart", {}),
    ],
)
async def test_another_customers_conversation_has_no_cart(
    sm: Sessionmaker,
    catalog: Catalog,
    ana: Buyer,
    ion: Buyer,
    name: str,
    arguments: dict[str, Any],
) -> None:
    """Ana's context pointed at Ion's conversation: no cart is read or written."""
    ion_ctx = await context_for(sm, ion.user_id, ion.conversation_id)
    await call(ion_ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=1)
    stolen = await context_for(sm, ana.user_id, ion.conversation_id)
    if name != "view_cart":
        arguments = {"variant_id": catalog.lamp_black, **arguments}

    result = await call(stolen, name, **arguments)

    assert error_code(result) == "cart_unavailable"
    lines = await cart_lines(sm)
    assert [(r.user_id, r.variant_id, r.quantity) for r in lines] == [
        (ion.user_id, catalog.lamp_black, 1)
    ]


async def test_carts_are_per_customer(
    sm: Sessionmaker, catalog: Catalog, ana: Buyer, ion: Buyer
) -> None:
    ana_ctx = await context_for(sm, ana.user_id, ana.conversation_id)
    ion_ctx = await context_for(sm, ion.user_id, ion.conversation_id)
    await call(ion_ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=2)

    ana_cart = data_of(await call(ana_ctx, "view_cart"), "cart")
    removed = await call(ana_ctx, "remove_from_cart", variant_id=catalog.lamp_black)

    assert ana_cart["lines"] == []
    assert error_code(removed) == "not_in_cart"
    ion_cart = data_of(await call(ion_ctx, "view_cart"), "cart")
    assert [ln["quantity"] for ln in ion_cart["lines"]] == [2]


async def test_carts_are_per_conversation(
    sm: Sessionmaker, catalog: Catalog, ana: Buyer
) -> None:
    """A1: a new conversation of the same customer starts with an empty cart."""
    first = await context_for(sm, ana.user_id, ana.conversation_id)
    await call(first, "add_to_cart", variant_id=catalog.lamp_black, quantity=1)
    later = await make_conversation(sm, ana.user_id)
    second = await context_for(sm, ana.user_id, later)

    assert data_of(await call(second, "view_cart"), "cart")["lines"] == []


@pytest.mark.parametrize("foreign", ["address", "card", "both"])
async def test_never_another_customers_address_or_card(
    sm: Sessionmaker, catalog: Catalog, ana: Buyer, ion: Buyer, foreign: str
) -> None:
    ctx = await context_for(sm, ana.user_id, ana.conversation_id)
    await call(ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=1)
    address = ion.address_id if foreign in ("address", "both") else ana.address_id
    card = ion.card_id if foreign in ("card", "both") else ana.card_id

    result = await call(
        ctx, "create_order_proposal", address_id=address, payment_method_id=card
    )

    expected = "payment_method_not_found" if foreign == "card" else "address_not_found"
    assert error_code(result) == expected
    assert await scalar(sm, "SELECT count(*) FROM order_proposals") == 0


async def test_checkout_profile_is_the_callers_own(
    sm: Sessionmaker, ana: Buyer, ion: Buyer
) -> None:
    ctx = await context_for(sm, ana.user_id, ana.conversation_id)

    data = data_of(await call(ctx, "get_checkout_profile"), "checkout_profile")

    assert [a["id"] for a in data["addresses"]] == [ana.address_id]
    assert [c["id"] for c in data["payment_methods"]] == [ana.card_id]
