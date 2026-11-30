"""Cancelling a placed order by voice (GH-38; brief §12.8, test 13; D-017; C-005).

- `create_cancellation_proposal`: the caller's own PLACED order (another user's is
  `not_found`, any other state `order_not_cancellable`), locked `FOR UPDATE`. A
  `cancellation` proposal with the order's lines, amounts and address, no card
  (the refund goes to the PaymentIntent), the fixed Romanian summary and the hash
  over the C-005 snapshot plus `order_id`. Open proposals of the conversation are
  invalidated (GH-36 A5).
- `order_changes`: the cancellation's revalidation: the order still PLACED.
- `start_cancellation`: PLACED → CANCELLING, inside the verify transaction.
- `refund`: after that commit, with no transaction open while Stripe is called
  (key `cancel-<proposal id>`, so a retry is the same refund); a successful refund
  moves the order to CANCELLED (`mark_cancelled`). `PaymentsError` propagates and
  leaves it CANCELLING.
- `mark_cancelled`: CANCELLING only; the stock back, `cancelled_at`, the refund id,
  the proposal PLACING → PLACED.
- `send_cancellation_email`: once per CANCELLED order; a `MailError` is logged.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import texts
from app.mail import MailError, MailProvider
from app.models import (
    Order,
    OrderItem,
    OrderProposal,
    ProductVariant,
    ProposalItem,
    User,
)
from app.orders.canonical import proposal_hash
from app.orders.cart import CheckoutError
from app.orders.placing import email_lines, give_stock_back, lock_order, order_items
from app.orders.proposals import (
    PROPOSAL_TTL,
    invalidate_open,
    lei,
    snapshot,
    transition,
)
from app.payments import PaymentsError, PaymentsProvider

logger = logging.getLogger(__name__)

# Refund statuses that count as done (Stripe: card refunds succeed or are pending).
REFUNDED = frozenset({"succeeded", "pending"})


def cancellation_summary(order: Order, items: list[OrderItem]) -> str:
    def item(line: OrderItem) -> str:
        unit = "bucată" if line.quantity == 1 else "bucăți"
        return f"{line.quantity} {unit} {line.product_name_snapshot}"

    return texts.CANCELLATION_SUMMARY.format(
        order_id=order.id,
        lines="; ".join(item(line) for line in items),
        total=lei(order.total_minor),
        brand=order.payment_method_brand.capitalize(),
        last4=order.payment_method_last4,
    )


async def create_cancellation_proposal(
    session: AsyncSession,
    *,
    user_id: int,
    conversation_id: int | None,
    order_id: int,
    now: datetime | None = None,
) -> int:
    """The new proposal's id; a `CheckoutError` when the order cannot be cancelled."""
    order = await lock_order(session, order_id)
    if order is None or order.user_id != user_id:
        raise CheckoutError("not_found", "No order with this id.")
    if order.status != "PLACED":
        raise CheckoutError(
            "order_not_cancellable", "Only a placed order can be cancelled."
        )
    await invalidate_open(session, user_id, conversation_id)

    items = await order_items(session, order.id)
    variants = {
        v.id: v
        for v in await session.scalars(
            select(ProductVariant).where(
                ProductVariant.id.in_([i.variant_id for i in items])
            )
        )
    }
    created = (now or datetime.now(UTC)).replace(microsecond=0)
    expires = created + PROPOSAL_TTL
    hashed = snapshot(
        items=[(i.variant_id, i.quantity, i.unit_price_minor) for i in items],
        subtotal_minor=order.subtotal_minor,
        shipping_minor=order.shipping_minor,
        total_minor=order.total_minor,
        payment_method_id=None,
        address=order.address_snapshot,
        expires_at=expires,
        order_id=order.id,
    )
    proposal = OrderProposal(
        user_id=user_id,
        conversation_id=conversation_id,
        kind="cancellation",
        status="PROPOSED",
        order_id=order.id,
        address_snapshot=order.address_snapshot,
        payment_method_id=None,
        subtotal_minor=order.subtotal_minor,
        shipping_minor=order.shipping_minor,
        total_minor=order.total_minor,
        summary_text=cancellation_summary(order, items),
        proposal_hash=proposal_hash(hashed),
        expires_at=expires,
        created_at=created,
    )
    session.add(proposal)
    await session.flush()
    # A2: the variant's version and stock only fill the columns; nothing reads them.
    session.add_all(
        ProposalItem(
            proposal_id=proposal.id,
            variant_id=i.variant_id,
            quantity=i.quantity,
            unit_price_minor=i.unit_price_minor,
            variant_version=variants[i.variant_id].version,
            stock_at_proposal=variants[i.variant_id].stock,
        )
        for i in items
    )
    await session.flush()
    return proposal.id


async def order_changes(
    session: AsyncSession, proposal: OrderProposal
) -> list[dict[str, Any]]:
    """Empty while the order is still PLACED (A7); the order stays locked."""
    order = None
    if proposal.order_id is not None:
        order = await lock_order(session, proposal.order_id)
    now = None if order is None else order.status
    if now == "PLACED":
        return []
    return [{"field": "order_status", "was": "PLACED", "now": now}]


async def start_cancellation(session: AsyncSession, order_id: int) -> None:
    """PLACED → CANCELLING; `order_changes` already checked it under the lock."""
    order = await lock_order(session, order_id)
    if order is None or order.status != "PLACED":  # pragma: no cover - checked
        raise LookupError("the order is no longer placed")
    order.status = "CANCELLING"
    await session.flush()


async def mark_cancelled(
    session: AsyncSession, order_id: int, proposal_id: int, refund_id: str
) -> Order | None:
    """CANCELLING → CANCELLED with the stock back; None when nothing moved."""
    order = await lock_order(session, order_id)
    if order is None or order.status != "CANCELLING":
        return None
    order.status = "CANCELLED"
    order.cancelled_at = datetime.now(UTC)
    order.stripe_refund_id = refund_id
    proposal = await session.scalar(
        select(OrderProposal)
        .where(OrderProposal.id == proposal_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if proposal is not None and proposal.status == "PLACING":
        transition(proposal, "PLACED")
    await give_stock_back(session, order.id)
    await session.flush()
    return order


@dataclass(frozen=True)
class Refund:
    """What `refund` did: the order's status after it, and the refund's status."""

    order_status: str
    refund_status: str
    total_minor: int


async def refund(
    session: AsyncSession, payments: PaymentsProvider, order_id: int, proposal_id: int
) -> Refund:
    """Refund the order's PaymentIntent; commits. `PaymentsError` propagates."""
    order = await session.get(Order, order_id, populate_existing=True)
    if order is None:  # pragma: no cover - the verify step just wrote it
        raise LookupError("no such order")
    payment_intent_id, total = order.stripe_payment_intent_id, order.total_minor
    await session.rollback()  # no transaction open while Stripe is called
    if payment_intent_id is None:
        raise PaymentsError("The order has no PaymentIntent to refund.")
    info = await payments.create_refund(
        payment_intent_id=payment_intent_id,
        idempotency_key=f"cancel-{proposal_id}",
        order_id=order_id,
    )
    if info.status in REFUNDED:
        await mark_cancelled(session, order_id, proposal_id, info.id)
    locked = await lock_order(session, order_id)
    status = "CANCELLING" if locked is None else locked.status
    await session.commit()
    return Refund(order_status=status, refund_status=info.status, total_minor=total)


async def send_cancellation_email(
    session: AsyncSession, mail: MailProvider | None, order_id: int
) -> bool:
    """Send the email of a CANCELLED order not yet emailed; True when sent. A
    `MailError` is logged and nothing is recorded (no retry; GH-38 observation)."""
    order = await lock_order(session, order_id)
    if (
        order is None
        or order.status != "CANCELLED"
        or order.cancellation_emailed_at is not None
    ):
        await session.rollback()
        return False
    if mail is None:
        await session.rollback()
        logger.warning(
            "order %s: no mail provider, cancellation email skipped", order_id
        )
        return False
    to = await session.scalar(select(User.email).where(User.id == order.user_id))
    items = await order_items(session, order.id)
    subject = texts.CANCELLATION_EMAIL_SUBJECT.format(order_id=order.id)
    body = texts.CANCELLATION_EMAIL_BODY.format(
        full_name=order.address_snapshot.get("full_name", ""),
        order_id=order.id,
        total=lei(order.total_minor),
        brand=order.payment_method_brand.capitalize(),
        last4=order.payment_method_last4,
        lines=email_lines(items),
    )
    try:
        await mail.send(to=str(to), subject=subject, text=body)
    except MailError:
        await session.rollback()
        logger.warning("order %s: cancellation email failed", order_id)
        return False
    order.cancellation_emailed_at = datetime.now(UTC)
    await session.commit()
    return True
