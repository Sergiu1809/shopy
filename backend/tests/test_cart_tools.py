"""The cart and checkout-profile tools on a committed database (GH-35; brief §7,
§10.2; C-003, PATTERN-001, PATTERN-002, PATTERN-003, D-010; A1, A2, A3, A5, A8).

One cart per conversation, created on the first add (A1); quantities 1–10 per line
(A2); totals computed on the server (`app.orders.pricing`); an empty cart costs 0
(A3); without a conversation (the eval runner) every cart tool answers
`cart_unavailable` (A5). The checkout profile lists the caller's addresses (no
phone, A8), cards (brand and last4) and preferences.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.agent.tools import ToolContext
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
from tests.indexing_data import (
    execute,
    make_product,
    make_shop,
    make_variant,
    rows,
    scalar,
)
from tests.tool_data import Catalog, make_catalog, make_customer, set_preferences

CART_TOOLS = [
    ("add_to_cart", {"variant_id": 1, "quantity": 1}),
    ("update_cart_item", {"variant_id": 1, "quantity": 1}),
    ("remove_from_cart", {"variant_id": 1}),
    ("view_cart", {}),
    ("create_order_proposal", {"address_id": 1, "payment_method_id": 1}),
]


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


def line(
    variant_id: int,
    product_id: int,
    name: str,
    brand: str,
    attributes: dict[str, Any],
    quantity: int,
    unit_price_minor: int,
) -> dict[str, Any]:
    return {
        "variant_id": variant_id,
        "product_id": product_id,
        "name": name,
        "brand": brand,
        "attributes": attributes,
        "quantity": quantity,
        "unit_price_minor": unit_price_minor,
        "line_total_minor": unit_price_minor * quantity,
    }


def hoodie_s(c: Catalog, quantity: int) -> dict[str, Any]:
    return line(
        c.hoodie_s_black,
        c.hoodie,
        "Hanorac Nike",
        "Nike",
        {"size": "S", "color": "negru"},
        quantity,
        24999,
    )


def lamp(c: Catalog, quantity: int) -> dict[str, Any]:
    return line(
        c.lamp_black,
        c.lamp,
        "Lampă de birou",
        "Philips",
        {"color": "negru"},
        quantity,
        15000,
    )


def cart(lines: list[dict[str, Any]], sub: int, ship: int) -> dict[str, Any]:
    return {
        "lines": lines,
        "subtotal_minor": sub,
        "shipping_minor": ship,
        "total_minor": sub + ship,
    }


async def cart_rows(sm: Sessionmaker) -> int:
    return int(await scalar(sm, "SELECT count(*) FROM carts"))


# --- the cart -------------------------------------------------------------------


async def test_empty_cart_costs_nothing(sm: Sessionmaker, ctx: ToolContext) -> None:
    data = data_of(await call(ctx, "view_cart"), "cart")

    assert data == cart([], 0, 0)
    assert await cart_rows(sm) == 0  # A1: created on the first add only


async def test_add_creates_the_cart_and_prices_it(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    data = data_of(
        await call(ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=1),
        "cart",
    )

    assert data == cart([lamp(catalog, 1)], 15000, 1999)
    [row] = await rows(sm, "SELECT user_id, conversation_id FROM carts")
    assert (row.user_id, row.conversation_id) == (
        buyer.user_id,
        buyer.conversation_id,
    )
    assert data_of(await call(ctx, "view_cart"), "cart") == data


async def test_adding_again_adds_up_and_lines_keep_their_order(
    ctx: ToolContext, catalog: Catalog
) -> None:
    await call(ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=1)
    await call(ctx, "add_to_cart", variant_id=catalog.hoodie_s_black, quantity=1)

    data = data_of(
        await call(ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=1),
        "cart",
    )

    # 2 × 15000 + 24999 = 54999 ≥ 20000: free shipping.
    assert data == cart([lamp(catalog, 2), hoodie_s(catalog, 1)], 54999, 0)


async def test_update_sets_the_quantity(ctx: ToolContext, catalog: Catalog) -> None:
    await call(ctx, "add_to_cart", variant_id=catalog.hoodie_s_black, quantity=1)

    data = data_of(
        await call(
            ctx, "update_cart_item", variant_id=catalog.hoodie_s_black, quantity=3
        ),
        "cart",
    )

    assert data == cart([hoodie_s(catalog, 3)], 74997, 0)


async def test_remove_drops_the_line(ctx: ToolContext, catalog: Catalog) -> None:
    await call(ctx, "add_to_cart", variant_id=catalog.hoodie_s_black, quantity=1)
    await call(ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=1)

    data = data_of(
        await call(ctx, "remove_from_cart", variant_id=catalog.hoodie_s_black), "cart"
    )

    assert data == cart([lamp(catalog, 1)], 15000, 1999)


@pytest.mark.parametrize("name", ["update_cart_item", "remove_from_cart"])
async def test_a_line_not_in_the_cart(
    ctx: ToolContext, catalog: Catalog, name: str
) -> None:
    arguments: dict[str, Any] = {"variant_id": catalog.lamp_black}
    if name == "update_cart_item":
        arguments["quantity"] = 2

    assert error_code(await call(ctx, name, **arguments)) == "not_in_cart"


async def test_quantity_limit_counts_the_whole_line(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    """A2: at most 10 of one variant; stock high enough to test the limit alone."""
    await execute(
        sm, "UPDATE product_variants SET stock = 50 WHERE id = :v", v=catalog.lamp_black
    )
    await call(ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=7)

    result = await call(ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=4)

    assert error_code(result) == "quantity_limit"
    view = data_of(await call(ctx, "view_cart"), "cart")
    assert [ln["quantity"] for ln in view["lines"]] == [7]
    full = await call(ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=3)
    assert [ln["quantity"] for ln in data_of(full, "cart")["lines"]] == [10]


@pytest.mark.parametrize(
    ("name", "variant", "quantity"),
    [
        ("add_to_cart", "hoodie_m_black", 1),  # stock 0
        ("add_to_cart", "hoodie_m_white", 4),  # stock 3
        ("update_cart_item", "hoodie_s_black", 6),  # stock 5
    ],
)
async def test_insufficient_stock(
    ctx: ToolContext, catalog: Catalog, name: str, variant: str, quantity: int
) -> None:
    await call(ctx, "add_to_cart", variant_id=catalog.hoodie_s_black, quantity=1)

    result = await call(
        ctx, name, variant_id=getattr(catalog, variant), quantity=quantity
    )

    assert error_code(result) == "insufficient_stock"
    view = data_of(await call(ctx, "view_cart"), "cart")
    assert view == cart([hoodie_s(catalog, 1)], 24999, 0)


async def test_adding_past_the_stock(ctx: ToolContext, catalog: Catalog) -> None:
    await call(ctx, "add_to_cart", variant_id=catalog.hoodie_m_white, quantity=2)

    result = await call(
        ctx, "add_to_cart", variant_id=catalog.hoodie_m_white, quantity=2
    )

    assert error_code(result) == "insufficient_stock"


async def test_unknown_or_foreign_variant(sm: Sessionmaker, ctx: ToolContext) -> None:
    other = await make_shop(sm)
    product = await make_product(sm, other)
    foreign = await make_variant(sm, product, "ALT-1")

    for variant_id in (foreign, 9_000_000_000):
        result = await call(ctx, "add_to_cart", variant_id=variant_id, quantity=1)
        assert error_code(result) == "not_found"
    assert await cart_rows(sm) == 0


async def test_cart_reads_live_prices(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog
) -> None:
    await call(ctx, "add_to_cart", variant_id=catalog.lamp_black, quantity=1)
    await execute(
        sm,
        "UPDATE product_variants SET price_minor = 21000 WHERE id = :v",
        v=catalog.lamp_black,
    )

    data = data_of(await call(ctx, "view_cart"), "cart")

    assert data["lines"][0]["unit_price_minor"] == 21000
    assert (data["subtotal_minor"], data["shipping_minor"]) == (21000, 0)


@pytest.mark.parametrize(("name", "arguments"), CART_TOOLS)
async def test_no_conversation_no_cart(
    sm: Sessionmaker, buyer: Buyer, name: str, arguments: dict[str, Any]
) -> None:
    """A5: the eval runner has no conversation, so no cart."""
    ctx = await context_for(sm, buyer.user_id, None)

    assert error_code(await call(ctx, name, **arguments)) == "cart_unavailable"
    assert await cart_rows(sm) == 0


# --- the checkout profile (A8) ------------------------------------------------------


async def test_checkout_profile(
    sm: Sessionmaker, ctx: ToolContext, buyer: Buyer
) -> None:
    work = await add_address(
        sm,
        buyer.user_id,
        is_default=False,
        label=None,
        full_name="Ana Popescu",
        street="Bd. Eroilor 10",
        city="Brașov",
        county="Brașov",
        postal_code="500007",
    )
    second_card = await add_card(
        sm, buyer.user_id, brand="mastercard", last4="4444", is_primary=False
    )
    await set_preferences(sm, buyer.user_id, {"clothing": "M"}, ["Nike"])
    other = await make_buyer(sm, await make_customer(sm, "ion@example.ro"))

    data = data_of(await call(ctx, "get_checkout_profile"), "checkout_profile")

    assert data == {
        "addresses": [
            {
                "id": buyer.address_id,
                "label": "Acasă",
                "full_name": "Ana Popescu",
                "street": "Str. Lalelelor 5",
                "city": "Cluj-Napoca",
                "county": "Cluj",
                "postal_code": "400001",
                "is_default": True,
            },
            {
                "id": work,
                "label": None,
                "full_name": "Ana Popescu",
                "street": "Bd. Eroilor 10",
                "city": "Brașov",
                "county": "Brașov",
                "postal_code": "500007",
                "is_default": False,
            },
        ],
        "payment_methods": [
            {
                "id": buyer.card_id,
                "brand": "visa",
                "last4": "4242",
                "exp_month": 12,
                "exp_year": 2030,
                "is_primary": True,
            },
            {
                "id": second_card,
                "brand": "mastercard",
                "last4": "4444",
                "exp_month": 12,
                "exp_year": 2030,
                "is_primary": False,
            },
        ],
        "preferences": {"sizes": {"clothing": "M"}, "preferred_brands": ["Nike"]},
    }
    assert other.address_id not in [a["id"] for a in data["addresses"]]
    assert "+40712345678" not in str(data)  # A8: no phone


async def test_empty_checkout_profile(sm: Sessionmaker, catalog: Catalog) -> None:
    user = await make_customer(sm, "gol@example.ro")
    ctx = await context_for(sm, user, None)

    data = data_of(await call(ctx, "get_checkout_profile"), "checkout_profile")

    assert data == {
        "addresses": [],
        "payment_methods": [],
        "preferences": {"sizes": {}, "preferred_brands": []},
    }
