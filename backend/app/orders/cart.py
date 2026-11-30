"""The cart of one conversation (GH-35; brief §7, §10.2; D-018, PATTERN-001, A1–A3).

A cart belongs to one conversation of its user, created on the first add (A1). Every
read checks both ids: another user's conversation has no cart for the caller (test
16). Lines read live prices from `product_variants` and skip archived variants
(Q-017); the totals come from `app.orders.pricing`. A refusal the caller can explain
is a `CheckoutError` with a machine code and an English message.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Cart, CartItem, Conversation, Product, ProductVariant
from app.orders.pricing import price

MAX_QUANTITY = 10  # of one variant per cart line (A2)


class CheckoutError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def cart_unavailable() -> CheckoutError:
    return CheckoutError("cart_unavailable", "No cart is available in this session.")


@dataclass(frozen=True)
class CartLine:
    variant_id: int
    product_id: int
    name: str
    brand: str
    attributes: dict[str, Any]
    quantity: int
    unit_price_minor: int
    stock: int
    variant_version: int


async def cart_id(
    session: AsyncSession,
    *,
    user_id: int,
    conversation_id: int | None,
    create: bool,
) -> int | None:
    """The conversation's cart; None when it has none yet and `create` is false.
    `cart_unavailable` without a conversation of this user (A5, test 16)."""
    if conversation_id is None:
        raise cart_unavailable()
    owned = await session.scalar(
        select(Conversation.id).where(
            Conversation.id == conversation_id, Conversation.user_id == user_id
        )
    )
    if owned is None:
        raise cart_unavailable()
    found = await session.scalar(
        select(Cart.id).where(
            Cart.conversation_id == conversation_id, Cart.user_id == user_id
        )
    )
    if found is not None or not create:
        return found
    await session.execute(
        insert(Cart)
        .values(user_id=user_id, conversation_id=conversation_id)
        .on_conflict_do_nothing(index_elements=[Cart.conversation_id])
    )
    return await session.scalar(
        select(Cart.id).where(Cart.conversation_id == conversation_id)
    )


async def cart_lines(
    session: AsyncSession, cart: int | None, *, lock: bool = False
) -> list[CartLine]:
    """The lines in the order they were added; `lock` holds the variants (FOR SHARE)
    until the transaction ends."""
    if cart is None:
        return []
    query = (
        select(CartItem.quantity, ProductVariant, Product.name, Product.brand)
        .join(ProductVariant, ProductVariant.id == CartItem.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(CartItem.cart_id == cart, ProductVariant.archived_at.is_(None))
        .order_by(CartItem.id)
    )
    if lock:
        query = query.with_for_update(read=True, of=ProductVariant)
    rows = await session.execute(query.execution_options(populate_existing=True))
    return [
        CartLine(
            variant_id=row.ProductVariant.id,
            product_id=row.ProductVariant.product_id,
            name=row.name,
            brand=row.brand,
            attributes=dict(row.ProductVariant.attributes),
            quantity=row.quantity,
            unit_price_minor=row.ProductVariant.price_minor,
            stock=row.ProductVariant.stock,
            variant_version=row.ProductVariant.version,
        )
        for row in rows
    ]


def line_data(line: CartLine, unit_price_minor: int, quantity: int) -> dict[str, Any]:
    return {
        "variant_id": line.variant_id,
        "product_id": line.product_id,
        "name": line.name,
        "brand": line.brand,
        "attributes": line.attributes,
        "quantity": quantity,
        "unit_price_minor": unit_price_minor,
        "line_total_minor": unit_price_minor * quantity,
    }


def cart_data(lines: list[CartLine]) -> dict[str, Any]:
    """The cart as the tools and `ui.cart_updated` show it (C-002, C-003)."""
    totals = price((line.unit_price_minor, line.quantity) for line in lines)
    return {
        "lines": [line_data(ln, ln.unit_price_minor, ln.quantity) for ln in lines],
        "subtotal_minor": totals.subtotal_minor,
        "shipping_minor": totals.shipping_minor,
        "total_minor": totals.total_minor,
    }


async def read_cart(
    session: AsyncSession, *, user_id: int, conversation_id: int | None
) -> dict[str, Any]:
    cart = await cart_id(
        session, user_id=user_id, conversation_id=conversation_id, create=False
    )
    return cart_data(await cart_lines(session, cart))


async def _variant(
    session: AsyncSession, store_id: int, variant_id: int
) -> ProductVariant:
    variant = await session.scalar(
        select(ProductVariant)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            ProductVariant.id == variant_id,
            Product.store_id == store_id,
            ProductVariant.archived_at.is_(None),
        )
    )
    if variant is None:
        raise CheckoutError("not_found", "No product variant with this id.")
    return variant


async def _line(session: AsyncSession, cart: int | None, variant_id: int) -> CartItem:
    item = None
    if cart is not None:
        item = await session.scalar(
            select(CartItem).where(
                CartItem.cart_id == cart, CartItem.variant_id == variant_id
            )
        )
    if item is None:
        raise CheckoutError("not_in_cart", "This variant is not in the cart.")
    return item


def _check(variant: ProductVariant, quantity: int) -> None:
    if quantity > MAX_QUANTITY:
        raise CheckoutError(
            "quantity_limit", f"At most {MAX_QUANTITY} of one variant per order."
        )
    if quantity > variant.stock:
        raise CheckoutError("insufficient_stock", "Not enough stock for this quantity.")


async def add_item(
    session: AsyncSession,
    *,
    user_id: int,
    store_id: int,
    conversation_id: int | None,
    variant_id: int,
    quantity: int,
) -> None:
    """Adds to the variant's line (a new line when it has none)."""
    cart = await cart_id(
        session, user_id=user_id, conversation_id=conversation_id, create=False
    )
    variant = await _variant(session, store_id, variant_id)
    if cart is None:  # the first add creates the cart (A1)
        cart = await cart_id(
            session, user_id=user_id, conversation_id=conversation_id, create=True
        )
        assert cart is not None
    current = await session.scalar(
        select(CartItem).where(
            CartItem.cart_id == cart, CartItem.variant_id == variant_id
        )
    )
    total = quantity + (current.quantity if current is not None else 0)
    _check(variant, total)
    if current is None:
        session.add(CartItem(cart_id=cart, variant_id=variant_id, quantity=total))
    else:
        current.quantity = total
    await session.flush()


async def update_item(
    session: AsyncSession,
    *,
    user_id: int,
    store_id: int,
    conversation_id: int | None,
    variant_id: int,
    quantity: int,
) -> None:
    cart = await cart_id(
        session, user_id=user_id, conversation_id=conversation_id, create=False
    )
    item = await _line(session, cart, variant_id)
    _check(await _variant(session, store_id, variant_id), quantity)
    item.quantity = quantity
    await session.flush()


async def remove_item(
    session: AsyncSession,
    *,
    user_id: int,
    conversation_id: int | None,
    variant_id: int,
) -> None:
    cart = await cart_id(
        session, user_id=user_id, conversation_id=conversation_id, create=False
    )
    await session.delete(await _line(session, cart, variant_id))
    await session.flush()
