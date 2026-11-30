"""`POST /webhooks/stripe` (GH-33 A5; C-004) and brief test 23.

The real Stripe signature check runs (the `stripe` SDK's `Webhook.construct_event`)
with a synthetic secret; the header is built here the way Stripe documents it:
`t=<unix time>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">`. No network.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest
from httpx import AsyncClient

from tests.conftest import assert_error

URL = "/webhooks/stripe"
SECRET = "whsec_test_synthetic"
EVENT = {
    "id": "evt_test_1",
    "object": "event",
    "type": "setup_intent.succeeded",
    "data": {"object": {"id": "seti_1", "object": "setup_intent"}},
}
PAYLOAD = json.dumps(EVENT).encode()


def signature(payload: bytes, secret: str = SECRET, at: int | None = None) -> str:
    timestamp = int(time.time()) if at is None else at
    signed = f"{timestamp}.".encode() + payload
    digest = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


@pytest.fixture
def secret(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    return SECRET


async def test_valid_event_is_acknowledged(client: AsyncClient, secret: str) -> None:
    response = await client.post(
        URL,
        content=PAYLOAD,
        headers={
            "Content-Type": "application/json",
            "Stripe-Signature": signature(PAYLOAD),
        },
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"received": True}


@pytest.mark.parametrize(
    "case",
    ["missing", "garbage", "wrong-secret", "tampered", "old-timestamp", "not-json"],
)
async def test_23_invalid_signature_is_rejected(
    case: str, client: AsyncClient, secret: str
) -> None:
    payload = PAYLOAD
    headers = {"Content-Type": "application/json"}
    if case == "garbage":
        headers["Stripe-Signature"] = "t=1,v1=deadbeef"
    elif case == "wrong-secret":
        headers["Stripe-Signature"] = signature(PAYLOAD, "whsec_test_other")
    elif case == "tampered":
        headers["Stripe-Signature"] = signature(PAYLOAD)
        payload = PAYLOAD.replace(b"seti_1", b"seti_2")
    elif case == "old-timestamp":
        headers["Stripe-Signature"] = signature(PAYLOAD, at=int(time.time()) - 3600)
    elif case == "not-json":
        payload = b"not json"
        headers["Stripe-Signature"] = signature(payload)

    response = await client.post(URL, content=payload, headers=headers)

    assert_error(response, 400, "invalid_signature")


async def test_without_secret_is_503(client: AsyncClient) -> None:
    response = await client.post(
        URL,
        content=PAYLOAD,
        headers={
            "Content-Type": "application/json",
            "Stripe-Signature": signature(PAYLOAD),
        },
    )
    assert_error(response, 503, "webhooks_unavailable")


async def test_needs_no_token(client: AsyncClient, secret: str) -> None:
    """Stripe calls it: no Authorization header, the signature is the check."""
    response = await client.post(
        URL, content=PAYLOAD, headers={"Stripe-Signature": signature(PAYLOAD)}
    )
    assert response.status_code == 200
