"""Placing an order, paying for it, and what follows (GH-37; brief §7, §12.7, §12.9;
C-004, D-014, PATTERN-012).

- `place_order`: inside `confirm_proposal`'s transaction, after revalidation (the
  variants are locked `FOR UPDATE`): takes the stock and writes the order (PLACING)
  with snapshot lines. The variant `version` is not bumped (D-014).
- `pay`: after the PLACING commit. Creates the PaymentIntent (idempotency key = the
  proposal id, so a retry is the same charge) and stores its id. A decline fails the
  order at once (`mark_failed`); any other Stripe error leaves it PLACING.
- `mark_placed` / `mark_failed`: the webhook's moves (and the decline's). They lock
  the order, act only while it is PLACING (a replay changes nothing) and move the
  proposal through `transition`. A failure gives the stock back.
- `send_confirmation_email`: once per PLACED order, tracked by
  `confirmation_emailed_at`, set only after a successful send.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import texts
from app.mail import MailProvider
from app.models import (
    Order,
    OrderItem,
    OrderProposal,
    PaymentMethod,
    Product,
    ProductVariant,
    ProposalItem,
    User,
)
from app.orders.proposals import lei, rfc3339, transition
from app.payments import PaymentDeclined, PaymentsProvider

logger = logging.getLogger(__name__)

# Shown in the email, the order view and `get_order_status`; never in a prompt.
# Provisional until Q-002 (shipping policy) is answered (GH-37 A6).
DELIVERY_ESTIMATE = "2–4 zile lucrătoare"


async def place_order(session: AsyncSession, proposal: OrderProposal) -> int:
    """The order of a revalidated proposal; its variants are already locked."""
    card = await session.get(PaymentMethod, proposal.payment_method_id)
    if card is None:  # revalidation checked it, under the same transaction
        raise LookupError("the proposal's card is gone")
    rows = await session.execute(
        select(ProposalItem, ProductVariant, Product.name)
        .join(ProductVariant, ProductVariant.id == ProposalItem.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(ProposalItem.proposal_id == proposal.id)
        .order_by(ProductVariant.id)
    )
    order = Order(
        user_id=proposal.user_id,
        proposal_id=proposal.id,
        status="PLACING",
        subtotal_minor=proposal.subtotal_minor,
        shipping_minor=proposal.shipping_minor,
        total_minor=proposal.total_minor,
        address_snapshot=proposal.address_snapshot,
        payment_method_brand=card.brand,
        payment_method_last4=card.last4,
    )
    session.add(order)
    await session.flush()
    for row in rows:
        item: ProposalItem = row.ProposalItem
        variant: ProductVariant = row.ProductVariant
        variant.stock -= item.quantity
        session.add(
            OrderItem(
                order_id=order.id,
                variant_id=variant.id,
                product_name_snapshot=row.name,
                quantity=item.quantity,
                unit_price_minor=item.unit_price_minor,
            )
        )
    await session.flush()
    return order.id


async def lock_order(session: AsyncSession, order_id: int) -> Order | None:
    order: Order | None = await session.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return order


async def _move_proposal(session: AsyncSession, order: Order, status: str) -> None:
    proposal = await session.scalar(
        select(OrderProposal)
        .where(OrderProposal.id == order.proposal_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if proposal is not None and proposal.status == "PLACING":
        transition(proposal, status)


async def mark_placed(
    session: AsyncSession, order_id: int, payment_intent_id: str | None = None
) -> Order | None:
    """PLACING → PLACED; the order when it moved, None otherwise. Not committed."""
    order = await lock_order(session, order_id)
    if order is None or order.status != "PLACING":
        return None
    if order.stripe_payment_intent_id is None and payment_intent_id:
        order.stripe_payment_intent_id = payment_intent_id
    order.status = "PLACED"
    order.placed_at = datetime.now(UTC)
    await _move_proposal(session, order, "PLACED")
    await session.flush()
    return order


async def mark_failed(
    session: AsyncSession, order_id: int, payment_intent_id: str | None = None
) -> Order | None:
    """PLACING → PAYMENT_FAILED, the stock given back; None when nothing moved."""
    order = await lock_order(session, order_id)
    if order is None or order.status != "PLACING":
        return None
    if order.stripe_payment_intent_id is None and payment_intent_id:
        order.stripe_payment_intent_id = payment_intent_id
    order.status = "PAYMENT_FAILED"
    await _move_proposal(session, order, "PAYMENT_FAILED")
    await give_stock_back(session, order.id)
    return order


async def give_stock_back(session: AsyncSession, order_id: int) -> None:
    """Add the order's quantities back to its variants (locked in id order)."""
    rows = await session.execute(
        select(OrderItem, ProductVariant)
        .join(ProductVariant, ProductVariant.id == OrderItem.variant_id)
        .where(OrderItem.order_id == order_id)
        .order_by(ProductVariant.id)
        .with_for_update(of=ProductVariant)
        .execution_options(populate_existing=True)
    )
    for row in rows:
        row.ProductVariant.stock += row.OrderItem.quantity
    await session.flush()


@dataclass(frozen=True)
class Payment:
    """What `pay` did: the order's status after it, and the PaymentIntent."""

    order_status: str
    payment_status: str  # the PaymentIntent's, or "declined"
    payment_intent_id: str | None = None
    client_secret: str | None = None  # only for requires_action


async def pay(
    session: AsyncSession, payments: PaymentsProvider, order_id: int
) -> Payment:
    """Create (or, by its key, find again) the order's PaymentIntent; commits.
    `PaymentsError` other than a decline propagates, the order left PLACING."""
    row = (
        await session.execute(
            select(
                Order, PaymentMethod.stripe_payment_method_id, User.stripe_customer_id
            )
            .join(OrderProposal, OrderProposal.id == Order.proposal_id)
            .join(PaymentMethod, PaymentMethod.id == OrderProposal.payment_method_id)
            .join(User, User.id == Order.user_id)
            .where(Order.id == order_id)
        )
    ).one()
    order: Order = row.Order
    total, proposal_id = order.total_minor, order.proposal_id
    await session.rollback()  # no transaction open while Stripe is called
    try:
        intent = await payments.create_payment_intent(
            amount_minor=total,
            customer_id=row.stripe_customer_id,
            payment_method_id=row.stripe_payment_method_id,
            idempotency_key=str(proposal_id),
            order_id=order_id,
            proposal_id=proposal_id,
        )
    except PaymentDeclined:
        await mark_failed(session, order_id)
        locked = await lock_order(session, order_id)
        status = locked.status if locked is not None else "PLACING"
        await session.commit()
        return Payment(order_status=status, payment_status="declined")
    locked = await lock_order(session, order_id)
    status = "PLACING"
    if locked is not None:
        status = locked.status
        if locked.stripe_payment_intent_id is None:
            locked.stripe_payment_intent_id = intent.id
    await session.commit()
    return Payment(
        order_status=status,
        payment_status=intent.status,
        payment_intent_id=intent.id,
        client_secret=intent.client_secret,
    )


async def order_items(session: AsyncSession, order_id: int) -> list[OrderItem]:
    return list(
        await session.scalars(
            select(OrderItem)
            .where(OrderItem.order_id == order_id)
            .order_by(OrderItem.id)
        )
    )


def email_lines(items: list[OrderItem]) -> str:
    """One "- <quantity> x <name>: <unit price> lei" line per order line."""
    return "\n".join(
        f"- {i.quantity} x {i.product_name_snapshot}: {lei(i.unit_price_minor)} lei"
        for i in items
    )


def email_text(order: Order, items: list[OrderItem]) -> tuple[str, str]:
    """The Romanian subject and body, from the order's own values (D-021)."""
    address = order.address_snapshot
    lines = email_lines(items)
    subject = texts.ORDER_EMAIL_SUBJECT.format(order_id=order.id)
    body = texts.ORDER_EMAIL_BODY.format(
        order_id=order.id,
        lines=lines,
        subtotal=lei(order.subtotal_minor),
        shipping=lei(order.shipping_minor),
        total=lei(order.total_minor),
        brand=order.payment_method_brand,
        last4=order.payment_method_last4,
        full_name=address.get("full_name", ""),
        street=address.get("street", ""),
        city=address.get("city", ""),
        county=address.get("county", ""),
        postal_code=address.get("postal_code", ""),
        delivery_estimate=DELIVERY_ESTIMATE,
    )
    return subject, body


async def send_confirmation_email(
    session: AsyncSession, mail: MailProvider | None, order_id: int
) -> bool:
    """Send the email of a PLACED order not yet emailed; True when sent. The order
    stays locked while sending, so concurrent deliveries send it once. `MailError`
    propagates with nothing recorded (the webhook answers 500, Stripe retries)."""
    order = await lock_order(session, order_id)
    if order is None or order.status != "PLACED":
        await session.rollback()
        return False
    if order.confirmation_emailed_at is not None:
        await session.rollback()
        return False
    if mail is None:
        await session.rollback()
        logger.warning(
            "order %s: no mail provider, confirmation email skipped", order_id
        )
        return False
    to = await session.scalar(select(User.email).where(User.id == order.user_id))
    subject, body = email_text(order, await order_items(session, order.id))
    try:
        await mail.send(to=str(to), subject=subject, text=body)
    except BaseException:
        await session.rollback()
        raise
    order.confirmation_emailed_at = datetime.now(UTC)
    await session.commit()
    return True


async def order_view(
    session: AsyncSession, user_id: int, order_id: int | None = None
) -> dict[str, Any] | None:
    """One of the caller's orders (the latest when `order_id` is None), or None."""
    query = select(Order).where(Order.user_id == user_id)
    if order_id is None:
        query = query.order_by(Order.created_at.desc(), Order.id.desc()).limit(1)
    else:
        query = query.where(Order.id == order_id)
    order = await session.scalar(query)
    if order is None:
        return None
    items = await order_items(session, order.id)
    return {
        "id": order.id,
        "status": order.status,
        "items": [
            {
                "variant_id": i.variant_id,
                "name": i.product_name_snapshot,
                "quantity": i.quantity,
                "unit_price_minor": i.unit_price_minor,
            }
            for i in items
        ],
        "subtotal_minor": order.subtotal_minor,
        "shipping_minor": order.shipping_minor,
        "total_minor": order.total_minor,
        "address": order.address_snapshot,
        "payment_method": {
            "brand": order.payment_method_brand,
            "last4": order.payment_method_last4,
        },
        "delivery_estimate": DELIVERY_ESTIMATE,
        "created_at": rfc3339(order.created_at),
        "placed_at": None if order.placed_at is None else rfc3339(order.placed_at),
    }
