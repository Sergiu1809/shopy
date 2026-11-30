"""`/me/payment-methods` (GH-33 A1, A2, A6, A7; D-016, C-001, PATTERN-007).

Cards are added only here, through a Stripe SetupIntent and the Payment Element,
never by voice: no agent tool reaches these routes. The card is saved from
Stripe's own SetupIntent data (`POST /me/payment-methods {setup_intent_id}`), only
when it succeeded for the caller's own Customer; only the id, brand, last4 and
expiry are stored, and no Stripe id is ever returned. Stripe failures are 502
`payments_error`; without a provider (no `sk_test_` key) Stripe routes are 503.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.addresses import lock_user
from app.auth.dependencies import CurrentUser
from app.db import get_session
from app.errors import ApiError
from app.models import PaymentMethod
from app.payments import PaymentsError, PaymentsProvider
from app.schemas.payments import (
    PaymentMethodOut,
    SavePaymentMethodBody,
    SetupIntentOut,
)

router = APIRouter(prefix="/me/payment-methods", tags=["me"])

Session = Annotated[AsyncSession, Depends(get_session)]


def get_payments(request: Request) -> PaymentsProvider:
    payments: PaymentsProvider | None = getattr(request.app.state, "payments", None)
    if payments is None:
        raise ApiError(503, "payments_unavailable", "Payments are not configured.")
    return payments


Payments = Annotated[PaymentsProvider, Depends(get_payments)]


def _payments_error() -> ApiError:
    return ApiError(502, "payments_error", "The payment provider request failed.")


def _out(row: PaymentMethod) -> PaymentMethodOut:
    return PaymentMethodOut.model_validate(row, from_attributes=True)


async def _owned(db: AsyncSession, user_id: int, pm_id: int) -> PaymentMethod:
    row = await db.scalar(
        select(PaymentMethod).where(
            PaymentMethod.id == pm_id, PaymentMethod.user_id == user_id
        )
    )
    if row is None:
        raise ApiError(404, "not_found", "Payment method not found.")
    return row


@router.post("/setup-intent")
async def create_setup_intent(
    user: CurrentUser, db: Session, payments: Payments
) -> SetupIntentOut:
    """The Stripe Customer is created once, under the user row lock (brief §13)."""
    await lock_user(db, user.id)
    await db.refresh(user, ["stripe_customer_id"])
    try:
        if user.stripe_customer_id is None:
            user.stripe_customer_id = await payments.create_customer(user_id=user.id)
            await db.commit()
        intent = await payments.create_setup_intent(user.stripe_customer_id)
    except PaymentsError:
        raise _payments_error() from None
    return SetupIntentOut(client_secret=intent.client_secret)


@router.post("", status_code=201)
async def save_payment_method(
    body: SavePaymentMethodBody,
    user: CurrentUser,
    db: Session,
    payments: Payments,
    response: Response,
) -> PaymentMethodOut:
    """Idempotent: the same SetupIntent again returns the saved card with 200."""
    customer_id = user.stripe_customer_id
    if customer_id is None:
        raise ApiError(404, "not_found", "Setup not found.")
    try:
        intent = await payments.retrieve_setup_intent_card(body.setup_intent_id)
    except PaymentsError:
        raise _payments_error() from None
    if intent.customer_id != customer_id:
        raise ApiError(404, "not_found", "Setup not found.")
    if intent.status != "succeeded" or intent.card is None:
        raise ApiError(409, "setup_not_succeeded", "The card setup has not succeeded.")
    card = intent.card
    await lock_user(db, user.id)
    existing = await db.scalar(
        select(PaymentMethod).where(
            PaymentMethod.stripe_payment_method_id == card.payment_method_id
        )
    )
    if existing is not None:
        if existing.user_id != user.id:  # never: the Customer check is above
            raise ApiError(404, "not_found", "Setup not found.")
        response.status_code = 200
        return _out(existing)
    has_primary = await db.scalar(
        select(PaymentMethod.id).where(
            PaymentMethod.user_id == user.id, PaymentMethod.is_primary
        )
    )
    row = PaymentMethod(
        user_id=user.id,
        stripe_payment_method_id=card.payment_method_id,
        brand=card.brand,
        last4=card.last4,
        exp_month=card.exp_month,
        exp_year=card.exp_year,
        is_primary=has_primary is None,
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)
    await db.commit()
    return _out(row)


@router.get("")
async def list_payment_methods(
    user: CurrentUser, db: Session
) -> list[PaymentMethodOut]:
    rows = await db.scalars(
        select(PaymentMethod)
        .where(PaymentMethod.user_id == user.id)
        .order_by(PaymentMethod.id)
    )
    return [_out(r) for r in rows]


@router.post("/{pm_id}/primary")
async def set_primary(pm_id: int, user: CurrentUser, db: Session) -> PaymentMethodOut:
    await lock_user(db, user.id)
    row = await _owned(db, user.id, pm_id)
    if not row.is_primary:
        await db.execute(
            update(PaymentMethod)
            .where(PaymentMethod.user_id == user.id, PaymentMethod.is_primary)
            .values(is_primary=False)
        )
        row.is_primary = True
        await db.flush()
    await db.commit()
    return _out(row)


@router.delete("/{pm_id}", status_code=204)
async def delete_payment_method(
    pm_id: int, user: CurrentUser, db: Session, request: Request
) -> Response:
    """Detached in Stripe first; on a Stripe failure the row stays (A6)."""
    await lock_user(db, user.id)
    row = await _owned(db, user.id, pm_id)
    payments = get_payments(request)
    try:
        await payments.detach(row.stripe_payment_method_id)
    except PaymentsError:
        raise _payments_error() from None
    was_primary = row.is_primary
    await db.delete(row)
    await db.flush()
    if was_primary:
        successor = await db.scalar(
            select(PaymentMethod)
            .where(PaymentMethod.user_id == user.id)
            .order_by(PaymentMethod.id)
            .limit(1)
        )
        if successor is not None:
            successor.is_primary = True
    await db.commit()
    return Response(status_code=204)
