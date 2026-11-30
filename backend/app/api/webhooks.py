"""`POST /webhooks/stripe` (C-004; GH-33 A5, brief test 23).

No token: the signature over the raw body is the check. 400 `invalid_signature`
for an unsigned, wrongly signed, too old or unparsable event; 503 without
`STRIPE_WEBHOOK_SECRET`. P4a handles no event type yet: a verified event is
acknowledged and ignored (the PaymentIntent events arrive with P4d).
"""

import os

from fastapi import APIRouter, Request

from app.errors import ApiError
from app.payments import InvalidSignature, verify_event, webhook_secret

router = APIRouter(tags=["webhooks"])


@router.post("/webhooks/stripe")
async def stripe_webhook(request: Request) -> dict[str, bool]:
    secret = webhook_secret(os.environ)
    if secret is None:
        raise ApiError(503, "webhooks_unavailable", "Webhooks are not configured.")
    payload = await request.body()
    try:
        verify_event(payload, request.headers.get("stripe-signature"), secret)
    except InvalidSignature:
        raise ApiError(400, "invalid_signature", "Invalid signature.") from None
    return {"received": True}
