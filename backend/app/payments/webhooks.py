"""Stripe webhook signature check (C-004; GH-33 A5).

The raw request body is verified with `STRIPE_WEBHOOK_SECRET` by the official SDK
(HMAC-SHA256 over "<timestamp>.<body>", 300 s tolerance) before anything parses
it. No API key and no network call are needed.
"""

from __future__ import annotations

from collections.abc import Mapping

import stripe

WEBHOOK_SECRET_VARIABLE = "STRIPE_WEBHOOK_SECRET"


class InvalidSignature(Exception):
    """Unsigned, wrongly signed, too old or unparsable."""


def webhook_secret(env: Mapping[str, str]) -> str | None:
    return env.get(WEBHOOK_SECRET_VARIABLE, "").strip() or None


def verify_event(payload: bytes, signature: str | None, secret: str) -> stripe.Event:
    if not signature:
        raise InvalidSignature
    try:
        event: stripe.Event = stripe.Webhook.construct_event(payload, signature, secret)
    except (stripe.SignatureVerificationError, ValueError):
        raise InvalidSignature from None
    return event
