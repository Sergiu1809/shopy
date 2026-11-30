"""Payments providers (PATTERN-012, D-016; GH-33 A4, A9): an interface and Stripe.

Stripe runs in test mode only: `provider_from_env` builds the Stripe provider only
for an `sk_test_` key, refuses an `sk_live_` key (the api fails at startup, the seed
exits 1) and returns None otherwise. The official `stripe` SDK is synchronous here,
so every call runs in a worker thread. Errors never quote Stripe (its messages can
name ids or a masked key). Tests inject a stub (`tests/stubs.py`) or a fake client;
the real client is never built in a test (PATTERN-019).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

import stripe
from stripe import StripeClient as StripeClient
from stripe.params import (
    PaymentIntentCreateParams,
    RefundCreateParams,
    SetupIntentCreateParams,
)

SECRET_KEY_VARIABLE = "STRIPE_SECRET_KEY"
# Stripe's documented test payment method: a Visa ending in 4242 (brief §8).
TEST_CARD = "pm_card_visa"
# Retries on network errors (the SDK default is 0); its default timeout stays.
STRIPE_MAX_NETWORK_RETRIES = 2
CURRENCY = "ron"  # the store's currency (brief §8)

T = TypeVar("T")


class PaymentsError(Exception):
    """A failed payments call; the message never quotes the provider."""


class PaymentDeclined(PaymentsError):
    """The card was declined when the PaymentIntent was confirmed (GH-37 A3)."""


@dataclass(frozen=True)
class PaymentIntentInfo:
    """`client_secret` is kept only when the card needs 3-D Secure (GH-37)."""

    id: str
    status: str
    client_secret: str | None


@dataclass(frozen=True)
class RefundInfo:
    """A refund of a whole PaymentIntent (GH-38): its id and Stripe status."""

    id: str
    status: str


@dataclass(frozen=True)
class SetupIntentInfo:
    id: str
    client_secret: str


@dataclass(frozen=True)
class CardInfo:
    payment_method_id: str
    brand: str
    last4: str
    exp_month: int
    exp_year: int


@dataclass(frozen=True)
class SetupIntentCard:
    """A SetupIntent as Stripe reports it; `card` None when it holds no card."""

    status: str
    customer_id: str | None
    card: CardInfo | None


class PaymentsProvider(Protocol):
    async def create_customer(self, *, user_id: int) -> str: ...

    async def create_setup_intent(self, customer_id: str) -> SetupIntentInfo: ...

    async def retrieve_setup_intent_card(
        self, setup_intent_id: str
    ) -> SetupIntentCard: ...

    async def detach(self, payment_method_id: str) -> None: ...

    async def attach_test_card(self, customer_id: str) -> CardInfo: ...

    async def create_payment_intent(
        self,
        *,
        amount_minor: int,
        customer_id: str | None,
        payment_method_id: str,
        idempotency_key: str,
        order_id: int,
        proposal_id: int,
    ) -> PaymentIntentInfo: ...

    async def create_refund(
        self, *, payment_intent_id: str, idempotency_key: str, order_id: int
    ) -> RefundInfo: ...


def _card(payment_method: Any) -> CardInfo | None:
    card = getattr(payment_method, "card", None)
    if card is None:
        return None
    return CardInfo(
        payment_method_id=str(payment_method.id),
        brand=str(card.brand),
        last4=str(card.last4),
        exp_month=int(card.exp_month),
        exp_year=int(card.exp_year),
    )


def _id(value: Any) -> str | None:
    """An expandable field: an id string, an expanded object, or None."""
    if value is None or isinstance(value, str):
        return value
    return str(value.id)


class StripePaymentsProvider:
    def __init__(self, api_key: str, client: StripeClient | None = None) -> None:
        self._client = client or StripeClient(
            api_key, max_network_retries=STRIPE_MAX_NETWORK_RETRIES
        )

    async def _call(self, what: str, fn: Callable[[], T]) -> T:
        try:
            return await asyncio.to_thread(fn)
        except stripe.CardError:
            raise PaymentDeclined(f"Stripe {what} failed (CardError).") from None
        except stripe.StripeError as exc:
            # `from None`: the SDK error carries Stripe's text and the request.
            raise PaymentsError(
                f"Stripe {what} failed ({type(exc).__name__})."
            ) from None

    async def create_customer(self, *, user_id: int) -> str:
        customer = await self._call(
            "customer creation",
            lambda: self._client.v1.customers.create(
                params={"metadata": {"user_id": str(user_id)}}
            ),
        )
        return str(customer.id)

    async def create_setup_intent(self, customer_id: str) -> SetupIntentInfo:
        params: SetupIntentCreateParams = {
            "customer": customer_id,
            "usage": "on_session",
            "allowed_payment_method_types": ["card"],
        }
        intent = await self._call(
            "SetupIntent creation",
            lambda: self._client.v1.setup_intents.create(params=params),
        )
        if not intent.client_secret:
            raise PaymentsError("Stripe returned a SetupIntent without a secret.")
        return SetupIntentInfo(id=str(intent.id), client_secret=intent.client_secret)

    async def retrieve_setup_intent_card(self, setup_intent_id: str) -> SetupIntentCard:
        intent = await self._call(
            "SetupIntent lookup",
            lambda: self._client.v1.setup_intents.retrieve(
                setup_intent_id, params={"expand": ["payment_method"]}
            ),
        )
        payment_method = intent.payment_method
        card = None if isinstance(payment_method, str | None) else _card(payment_method)
        return SetupIntentCard(
            status=str(intent.status), customer_id=_id(intent.customer), card=card
        )

    async def detach(self, payment_method_id: str) -> None:
        await self._call(
            "card detach",
            lambda: self._client.v1.payment_methods.detach(payment_method_id),
        )

    async def attach_test_card(self, customer_id: str) -> CardInfo:
        payment_method = await self._call(
            "test card attach",
            lambda: self._client.v1.payment_methods.attach(
                TEST_CARD, params={"customer": customer_id}
            ),
        )
        card = _card(payment_method)
        if card is None:
            raise PaymentsError("Stripe returned a payment method without a card.")
        return card

    async def create_payment_intent(
        self,
        *,
        amount_minor: int,
        customer_id: str | None,
        payment_method_id: str,
        idempotency_key: str,
        order_id: int,
        proposal_id: int,
    ) -> PaymentIntentInfo:
        """Charge the saved card on session (GH-37 A2): confirmed at once, never a
        redirect; the same key returns the same PaymentIntent for 24 hours."""
        params: PaymentIntentCreateParams = {
            "amount": amount_minor,
            "currency": CURRENCY,
            "payment_method": payment_method_id,
            "confirm": True,
            "automatic_payment_methods": {
                "enabled": True,
                "allow_redirects": "never",
            },
            "metadata": {"order_id": str(order_id), "proposal_id": str(proposal_id)},
        }
        if customer_id is not None:
            params["customer"] = customer_id
        intent = await self._call(
            "PaymentIntent creation",
            lambda: self._client.v1.payment_intents.create(
                params=params, options={"idempotency_key": idempotency_key}
            ),
        )
        status = str(intent.status)
        secret = intent.client_secret if status == "requires_action" else None
        return PaymentIntentInfo(id=str(intent.id), status=status, client_secret=secret)

    async def create_refund(
        self, *, payment_intent_id: str, idempotency_key: str, order_id: int
    ) -> RefundInfo:
        """Refund the whole PaymentIntent (GH-38); the same key returns the same
        refund for 24 hours."""
        params: RefundCreateParams = {
            "payment_intent": payment_intent_id,
            "metadata": {"order_id": str(order_id)},
        }
        refund = await self._call(
            "refund creation",
            lambda: self._client.v1.refunds.create(
                params=params, options={"idempotency_key": idempotency_key}
            ),
        )
        return RefundInfo(id=str(refund.id), status=str(refund.status))


def provider_from_env(env: Mapping[str, str]) -> PaymentsProvider | None:
    """Stripe for an `sk_test_` key; RuntimeError for a live key; else None (A4)."""
    key = env.get(SECRET_KEY_VARIABLE, "").strip()
    if key.startswith(("sk_live_", "rk_live_")):
        raise RuntimeError(
            f"{SECRET_KEY_VARIABLE} is a live key; Shopy runs Stripe in test mode only."
        )
    if key.startswith("sk_test_"):
        return StripePaymentsProvider(api_key=key)
    return None
