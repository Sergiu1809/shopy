"""`POST /webhooks/stripe` (C-004; GH-33 A5, GH-37; brief test 23).

No token: the signature over the raw body is the check. 400 `invalid_signature`
for an unsigned, wrongly signed, too old or unparsable event; 503 without
`STRIPE_WEBHOOK_SECRET`.

GH-37: `payment_intent.succeeded` and `payment_intent.payment_failed` find the order
by `metadata.order_id` and move it only while it is PLACING (replays change
nothing; an unknown order is acknowledged). Succeeded: PLACED, committed, the
owner's sockets get `order.placed`, then the confirmation email once; a failed
send answers 500 so that Stripe delivers again. Failed: PAYMENT_FAILED with the
stock given back, then `order.payment_failed`. Other event types are acknowledged
and ignored.
"""

import json
import os
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.assistant import notify_user, order_payment_failed, order_placed
from app.db import get_session
from app.errors import ApiError
from app.mail import MailError, MailProvider
from app.orders.placing import mark_failed, mark_placed, send_confirmation_email
from app.payments import InvalidSignature, verify_event, webhook_secret

router = APIRouter(tags=["webhooks"])

Session = Annotated[AsyncSession, Depends(get_session)]


def _intent(payload: bytes) -> tuple[str, int | None, str | None]:
    """The event type, the order id from the metadata and the PaymentIntent id."""
    event: Any = json.loads(payload)
    kind = str(event.get("type", ""))
    obj = (event.get("data") or {}).get("object") or {}
    metadata = obj.get("metadata") or {}
    raw = str(metadata.get("order_id", ""))
    order_id = int(raw) if raw.isdigit() else None
    intent_id = obj.get("id")
    return kind, order_id, intent_id if isinstance(intent_id, str) else None


@router.post("/webhooks/stripe")
async def stripe_webhook(request: Request, db: Session) -> dict[str, bool]:
    secret = webhook_secret(os.environ)
    if secret is None:
        raise ApiError(503, "webhooks_unavailable", "Webhooks are not configured.")
    payload = await request.body()
    try:
        verify_event(payload, request.headers.get("stripe-signature"), secret)
    except InvalidSignature:
        raise ApiError(400, "invalid_signature", "Invalid signature.") from None
    kind, order_id, intent_id = _intent(payload)
    if order_id is None:
        return {"received": True}
    if kind == "payment_intent.succeeded":
        placed = await mark_placed(db, order_id, intent_id)
        await db.commit()
        if placed is not None:
            await notify_user(
                placed.user_id,
                order_placed(placed.id, placed.status, placed.total_minor),
            )
        mail: MailProvider | None = getattr(request.app.state, "mail", None)
        try:
            await send_confirmation_email(db, mail, order_id)
        except MailError:
            raise ApiError(
                500, "mail_error", "The confirmation email could not be sent."
            ) from None
    elif kind == "payment_intent.payment_failed":
        failed = await mark_failed(db, order_id, intent_id)
        await db.commit()
        if failed is not None:
            await notify_user(failed.user_id, order_payment_failed(failed.id))
    return {"received": True}
