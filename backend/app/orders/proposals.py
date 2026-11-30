"""Order proposals (GH-35; brief §12.1, §12.2, test 9; C-005, Q-010, D-010,
PATTERN-001, PATTERN-005).

`create_proposal` builds a proposal from the conversation's cart and DB values only,
in the caller's transaction: the caller's own address and card; each line's live
price, version and stock (the variants held FOR SHARE until the end, so an admin
edit waits); totals from the pricing module; `expires_at` = the creation second + 5
minutes; status PROPOSED; the fixed Romanian summary; `proposal_hash` over the
canonical snapshot (`snapshot`). The open proposals of the same user and
conversation become INVALIDATED in the same transaction (GH-36 A5).

`TRANSITIONS` and `transition` are the brief §12.1 state machine: every status
write goes through them (GH-36). `recompute_hash` rebuilds the hash from the stored
rows, `is_confirmable` and `expire_if_due` read the clock the caller passes.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.texts import PROPOSAL_SUMMARY
from app.models import (
    Address,
    OrderProposal,
    PaymentMethod,
    Product,
    ProductVariant,
    ProposalItem,
)
from app.orders.canonical import proposal_hash
from app.orders.cart import CartLine, CheckoutError, cart_id, cart_lines, line_data
from app.orders.pricing import price

PROPOSAL_TTL = timedelta(minutes=5)
# The brief §12.1 moves (GH-36); a state without an entry is final.
TRANSITIONS: dict[str, frozenset[str]] = {
    "PROPOSED": frozenset(
        {
            "AWAITING_BIOMETRIC",
            "PROPOSED",
            "SCREEN_FALLBACK",
            "CANCELLED",
            "INVALIDATED",
            "EXPIRED",
        }
    ),
    "SCREEN_FALLBACK": frozenset(
        {"AWAITING_BIOMETRIC", "CANCELLED", "INVALIDATED", "EXPIRED"}
    ),
    "AWAITING_BIOMETRIC": frozenset({"PLACING", "INVALIDATED", "EXPIRED"}),
    "PLACING": frozenset({"PLACED", "PAYMENT_FAILED"}),
}


class InvalidTransition(Exception):
    def __init__(self, old: str, new: str) -> None:
        super().__init__(f"{old} -> {new} is not allowed")


def transition(proposal: OrderProposal, new: str) -> None:
    """Move `proposal` to `new`, or raise `InvalidTransition` and leave it as is."""
    if new not in TRANSITIONS.get(proposal.status, frozenset()):
        raise InvalidTransition(proposal.status, new)
    proposal.status = new


# States a proposal can still be confirmed from (brief §12.1).
OPEN_STATES = frozenset({"PROPOSED", "SCREEN_FALLBACK", "AWAITING_BIOMETRIC"})
ADDRESS_FIELDS = (
    "label",
    "full_name",
    "phone",
    "street",
    "city",
    "county",
    "postal_code",
)


def rfc3339(moment: datetime) -> str:
    """UTC with seconds, as the hash holds it (Q-010): `2026-11-30T16:25:00Z`."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def lei(minor: int) -> str:
    """Bani as Romanian lei, decimal comma: 64998 → `649,98`."""
    return f"{minor // 100},{minor % 100:02d}"


def snapshot(
    *,
    items: list[tuple[int, int, int]],
    subtotal_minor: int,
    shipping_minor: int,
    total_minor: int,
    payment_method_id: int | None,
    address: dict[str, Any],
    expires_at: datetime,
    order_id: int | None = None,
) -> dict[str, Any]:
    """What the hash covers (C-005): `items` as (variant id, quantity, unit price),
    ordered by variant id; ids as strings, money in bani, expiry RFC 3339 (Q-010).
    A cancellation adds `order_id` (GH-38 A3); an order proposal has no such key,
    so its hash is unchanged."""
    value: dict[str, Any] = {
        "items": [
            {"variant_id": str(v), "quantity": q, "unit_price_minor": p}
            for v, q, p in sorted(items)
        ],
        "subtotal_minor": subtotal_minor,
        "shipping_minor": shipping_minor,
        "total_minor": total_minor,
        "payment_method_id": None
        if payment_method_id is None
        else str(payment_method_id),
        "address": address,
        "expires_at": rfc3339(expires_at),
    }
    if order_id is not None:
        value["order_id"] = str(order_id)
    return value


def _values(attributes: dict[str, Any]) -> str:
    rendered = [
        ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)
        for value in attributes.values()
    ]
    return ", ".join(rendered)


def summary_text(
    lines: list[CartLine], total_minor: int, card: PaymentMethod, address: Address
) -> str:
    def item(line: CartLine) -> str:
        # Romanian plural (gate B): 1 → "bucată", otherwise "bucăți"; quantities
        # are 1–10, so the "de bucăți" form (20+) never occurs.
        unit = "bucată" if line.quantity == 1 else "bucăți"
        text = f"{line.quantity} {unit} {line.name}"
        values = _values(line.attributes)
        return f"{text} ({values})" if values else text

    return PROPOSAL_SUMMARY.format(
        lines="; ".join(item(line) for line in lines),
        total=lei(total_minor),
        brand=card.brand.capitalize(),
        last4=card.last4,
        full_name=address.full_name,
        street=address.street,
        city=address.city,
        county=address.county,
        postal_code=address.postal_code,
    )


async def invalidate_open(
    session: AsyncSession, user_id: int, conversation_id: int | None
) -> None:
    """A5: one open proposal per conversation; the earlier ones are invalidated."""
    earlier = await session.scalars(
        select(OrderProposal)
        .where(
            OrderProposal.user_id == user_id,
            OrderProposal.conversation_id.is_(None)
            if conversation_id is None
            else OrderProposal.conversation_id == conversation_id,
            OrderProposal.status.in_(OPEN_STATES),
        )
        .order_by(OrderProposal.id)
        .with_for_update()
    )
    for open_proposal in earlier:
        transition(open_proposal, "INVALIDATED")


async def create_proposal(
    session: AsyncSession,
    *,
    user_id: int,
    conversation_id: int | None,
    address_id: int,
    payment_method_id: int,
    now: datetime | None = None,
) -> int:
    """The new proposal's id; a `CheckoutError` when it cannot be made."""
    cart = await cart_id(
        session, user_id=user_id, conversation_id=conversation_id, create=False
    )
    address = await session.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    )
    if address is None:
        raise CheckoutError("address_not_found", "No address with this id.")
    card = await session.scalar(
        select(PaymentMethod).where(
            PaymentMethod.id == payment_method_id, PaymentMethod.user_id == user_id
        )
    )
    if card is None:
        raise CheckoutError("payment_method_not_found", "No saved card with this id.")
    # Only the store's variants enter a cart (`add_item` checks the store).
    lines = await cart_lines(session, cart, lock=True)
    if not lines:
        raise CheckoutError("cart_empty", "The cart is empty.")
    if any(line.quantity > line.stock for line in lines):
        raise CheckoutError(
            "insufficient_stock", "Not enough stock for an item in the cart."
        )

    await invalidate_open(session, user_id, conversation_id)

    created = (now or datetime.now(UTC)).replace(microsecond=0)
    expires = created + PROPOSAL_TTL
    totals = price((line.unit_price_minor, line.quantity) for line in lines)
    address_snapshot = {name: getattr(address, name) for name in ADDRESS_FIELDS}
    hashed = snapshot(
        items=[(ln.variant_id, ln.quantity, ln.unit_price_minor) for ln in lines],
        subtotal_minor=totals.subtotal_minor,
        shipping_minor=totals.shipping_minor,
        total_minor=totals.total_minor,
        payment_method_id=card.id,
        address=address_snapshot,
        expires_at=expires,
    )
    proposal = OrderProposal(
        user_id=user_id,
        conversation_id=conversation_id,
        kind="order",
        status="PROPOSED",
        address_snapshot=address_snapshot,
        payment_method_id=card.id,
        subtotal_minor=totals.subtotal_minor,
        shipping_minor=totals.shipping_minor,
        total_minor=totals.total_minor,
        summary_text=summary_text(lines, totals.total_minor, card, address),
        proposal_hash=proposal_hash(hashed),
        expires_at=expires,
        created_at=created,
    )
    session.add(proposal)
    await session.flush()
    session.add_all(
        ProposalItem(
            proposal_id=proposal.id,
            variant_id=line.variant_id,
            quantity=line.quantity,
            unit_price_minor=line.unit_price_minor,
            variant_version=line.variant_version,
            stock_at_proposal=line.stock,
        )
        for line in lines
    )
    await session.flush()
    return proposal.id


async def _items(session: AsyncSession, proposal_id: int) -> list[ProposalItem]:
    return list(
        await session.scalars(
            select(ProposalItem)
            .where(ProposalItem.proposal_id == proposal_id)
            .order_by(ProposalItem.id)
        )
    )


async def recompute_hash(session: AsyncSession, proposal_id: int) -> str | None:
    """The hash of the proposal as stored now (C-005); None when it does not exist."""
    proposal = await session.get(OrderProposal, proposal_id, populate_existing=True)
    if proposal is None:
        return None
    items = await _items(session, proposal_id)
    return proposal_hash(
        snapshot(
            items=[(i.variant_id, i.quantity, i.unit_price_minor) for i in items],
            subtotal_minor=proposal.subtotal_minor,
            shipping_minor=proposal.shipping_minor,
            total_minor=proposal.total_minor,
            payment_method_id=proposal.payment_method_id,
            address=proposal.address_snapshot,
            expires_at=proposal.expires_at,
            order_id=proposal.order_id,
        )
    )


def is_confirmable(proposal: OrderProposal, now: datetime) -> bool:
    """Open and not past `expires_at` (brief test 9)."""
    return proposal.status in OPEN_STATES and now < proposal.expires_at


async def expire_if_due(
    session: AsyncSession, proposal: OrderProposal, now: datetime
) -> bool:
    """An open proposal at or past `expires_at` becomes EXPIRED; True when it did.
    The caller holds the row (FOR UPDATE) and commits."""
    if proposal.status not in OPEN_STATES or now < proposal.expires_at:
        return False
    transition(proposal, "EXPIRED")
    await session.flush()
    return True


async def proposal_view(
    session: AsyncSession, proposal_id: int, user_id: int
) -> dict[str, Any] | None:
    """The proposal as the tool result and `proposal.created` show it, never the
    hash (C-002, C-003); None when it is not this user's."""
    proposal = await session.scalar(
        select(OrderProposal).where(
            OrderProposal.id == proposal_id, OrderProposal.user_id == user_id
        )
    )
    if proposal is None:
        return None
    rows = await session.execute(
        select(ProposalItem, ProductVariant, Product.name, Product.brand)
        .join(ProductVariant, ProductVariant.id == ProposalItem.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(ProposalItem.proposal_id == proposal_id)
        .order_by(ProposalItem.id)
    )
    lines = []
    for row in rows:
        item: ProposalItem = row.ProposalItem
        variant: ProductVariant = row.ProductVariant
        line = CartLine(
            variant_id=variant.id,
            product_id=variant.product_id,
            name=row.name,
            brand=row.brand,
            attributes=dict(variant.attributes),
            quantity=item.quantity,
            unit_price_minor=item.unit_price_minor,
            stock=item.stock_at_proposal,
            variant_version=item.variant_version,
        )
        lines.append(line_data(line, item.unit_price_minor, item.quantity))
    card = None
    if proposal.payment_method_id is not None:
        card = await session.get(PaymentMethod, proposal.payment_method_id)
    view: dict[str, Any] = {
        "id": proposal.id,
        "status": proposal.status,
        "lines": lines,
        "subtotal_minor": proposal.subtotal_minor,
        "shipping_minor": proposal.shipping_minor,
        "total_minor": proposal.total_minor,
        "address": proposal.address_snapshot,
        "payment_method": None
        if card is None
        else {"id": card.id, "brand": card.brand, "last4": card.last4},
        "summary_text": proposal.summary_text,
        "expires_at": rfc3339(proposal.expires_at),
    }
    if proposal.kind == "cancellation":  # GH-38: an order proposal's view is as it was
        view["kind"] = proposal.kind
        view["order_id"] = proposal.order_id
    return view
