"""The payments provider (GH-33 A4, A9; D-016, PATTERN-012, PATTERN-019).

`StripePaymentsProvider` is tested with an injected fake client shaped like the
`stripe` 17.x `StripeClient.v1` services, returning real `stripe` objects built with
`construct_from`; the autouse guard fails any test that builds the real client.
No database, no network.
"""

from __future__ import annotations

from typing import Any

import pytest
import stripe

from app.payments import (
    CardInfo,
    PaymentDeclined,
    PaymentIntentInfo,
    PaymentsError,
    SetupIntentCard,
    SetupIntentInfo,
    provider_from_env,
)
from app.payments import provider as provider_module
from app.payments.provider import TEST_CARD, StripePaymentsProvider

KEY = "sk_test_synthetic"


def pm_object(pm_id: str = "pm_1") -> stripe.PaymentMethod:
    return stripe.PaymentMethod.construct_from(
        {
            "id": pm_id,
            "object": "payment_method",
            "card": {
                "brand": "visa",
                "last4": "4242",
                "exp_month": 8,
                "exp_year": 2031,
            },
        },
        KEY,
    )


class FakeService:
    def __init__(self, owner: FakeClient, name: str) -> None:
        self.owner = owner
        self.name = name

    def __getattr__(self, method: str) -> Any:
        def call(*args: Any, **kwargs: Any) -> Any:
            self.owner.calls.append((f"{self.name}.{method}", args, kwargs))
            if self.owner.fail_with is not None:
                raise self.owner.fail_with
            return self.owner.results[f"{self.name}.{method}"]

        return call


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.results: dict[str, Any] = {}
        self.fail_with: BaseException | None = None
        self.v1 = self
        self.customers = FakeService(self, "customers")
        self.setup_intents = FakeService(self, "setup_intents")
        self.payment_methods = FakeService(self, "payment_methods")
        self.payment_intents = FakeService(self, "payment_intents")  # GH-37


@pytest.fixture
def fake() -> FakeClient:
    return FakeClient()


@pytest.fixture
def provider(fake: FakeClient) -> StripePaymentsProvider:
    return StripePaymentsProvider(api_key=KEY, client=fake)  # type: ignore[arg-type]


async def test_create_customer(
    fake: FakeClient, provider: StripePaymentsProvider
) -> None:
    fake.results["customers.create"] = stripe.Customer.construct_from(
        {"id": "cus_1", "object": "customer"}, KEY
    )
    assert await provider.create_customer(user_id=7) == "cus_1"
    name, args, kwargs = fake.calls[0]
    assert name == "customers.create"
    params = kwargs.get("params", args[0] if args else None)
    assert params == {"metadata": {"user_id": "7"}}


async def test_create_setup_intent(
    fake: FakeClient, provider: StripePaymentsProvider
) -> None:
    fake.results["setup_intents.create"] = stripe.SetupIntent.construct_from(
        {"id": "seti_1", "object": "setup_intent", "client_secret": "seti_1_secret_x"},
        KEY,
    )
    result = await provider.create_setup_intent("cus_1")
    assert result == SetupIntentInfo(id="seti_1", client_secret="seti_1_secret_x")
    params: Any = fake.calls[0][2].get(
        "params", fake.calls[0][1][0] if fake.calls[0][1] else None
    )
    assert params["customer"] == "cus_1"
    assert params["usage"] == "on_session"
    assert params["allowed_payment_method_types"] == ["card"]


async def test_retrieve_setup_intent_card(
    fake: FakeClient, provider: StripePaymentsProvider
) -> None:
    fake.results["setup_intents.retrieve"] = stripe.SetupIntent.construct_from(
        {
            "id": "seti_1",
            "object": "setup_intent",
            "status": "succeeded",
            "customer": "cus_1",
            "payment_method": {
                "id": "pm_1",
                "object": "payment_method",
                "card": {
                    "brand": "visa",
                    "last4": "4242",
                    "exp_month": 8,
                    "exp_year": 2031,
                },
            },
        },
        KEY,
    )
    result = await provider.retrieve_setup_intent_card("seti_1")
    assert result == SetupIntentCard(
        status="succeeded",
        customer_id="cus_1",
        card=CardInfo(
            payment_method_id="pm_1",
            brand="visa",
            last4="4242",
            exp_month=8,
            exp_year=2031,
        ),
    )
    name, args, kwargs = fake.calls[0]
    assert args[0] == "seti_1"
    assert kwargs.get("params", args[1] if len(args) > 1 else None) == {
        "expand": ["payment_method"]
    }


async def test_retrieve_without_payment_method(
    fake: FakeClient, provider: StripePaymentsProvider
) -> None:
    fake.results["setup_intents.retrieve"] = stripe.SetupIntent.construct_from(
        {
            "id": "seti_1",
            "object": "setup_intent",
            "status": "requires_payment_method",
            "customer": "cus_1",
            "payment_method": None,
        },
        KEY,
    )
    result = await provider.retrieve_setup_intent_card("seti_1")
    assert result == SetupIntentCard(
        status="requires_payment_method", customer_id="cus_1", card=None
    )


async def test_detach(fake: FakeClient, provider: StripePaymentsProvider) -> None:
    fake.results["payment_methods.detach"] = pm_object()
    await provider.detach("pm_1")
    assert fake.calls[0][0] == "payment_methods.detach"
    assert fake.calls[0][1][0] == "pm_1"


async def test_attach_test_card(
    fake: FakeClient, provider: StripePaymentsProvider
) -> None:
    fake.results["payment_methods.attach"] = pm_object("pm_new")
    result = await provider.attach_test_card("cus_1")
    assert result == CardInfo(
        payment_method_id="pm_new",
        brand="visa",
        last4="4242",
        exp_month=8,
        exp_year=2031,
    )
    name, args, kwargs = fake.calls[0]
    assert args[0] == TEST_CARD == "pm_card_visa"
    assert kwargs.get("params", args[1] if len(args) > 1 else None) == {
        "customer": "cus_1"
    }


async def test_errors_never_quote_stripe(
    fake: FakeClient, provider: StripePaymentsProvider
) -> None:
    fake.fail_with = stripe.InvalidRequestError(  # type: ignore[no-untyped-call]
        "No such customer: 'cus_secret'; key sk_test_***abc", param="customer"
    )
    with pytest.raises(PaymentsError) as caught:
        await provider.create_setup_intent("cus_secret")
    assert "cus_secret" not in str(caught.value)
    assert "sk_test" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


# --- provider selection ---------------------------------------------------------------


@pytest.mark.parametrize(
    "env", [{}, {"STRIPE_SECRET_KEY": ""}, {"STRIPE_SECRET_KEY": "change-me"}]
)
def test_no_test_key_no_provider(env: dict[str, str]) -> None:
    assert provider_from_env(env) is None


def test_live_key_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError) as caught:
        provider_from_env({"STRIPE_SECRET_KEY": "sk_live_synthetic"})
    assert "sk_live_synthetic" not in str(caught.value)
    assert "STRIPE_SECRET_KEY" in str(caught.value)


def test_test_key_builds_stripe_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[Any] = []

    def build(key: str, **kw: Any) -> FakeClient:
        built.append((key, kw))
        return FakeClient()

    monkeypatch.setattr(provider_module, "StripeClient", build)
    result = provider_from_env({"STRIPE_SECRET_KEY": KEY})
    assert isinstance(result, StripePaymentsProvider)
    assert built[0][0] == KEY


def test_real_client_is_guarded() -> None:
    with pytest.raises(pytest.fail.Exception, match="real Stripe client"):
        StripePaymentsProvider(api_key=KEY)
    with pytest.raises(pytest.fail.Exception, match="real Stripe client"):
        stripe.StripeClient(KEY)


# --- GH-37: the PaymentIntent ---------------------------------------------------------


def pi_object(status: str) -> stripe.PaymentIntent:
    return stripe.PaymentIntent.construct_from(
        {
            "id": "pi_1",
            "object": "payment_intent",
            "status": status,
            "client_secret": "pi_1_secret_x",
        },
        KEY,
    )


async def pay(provider: StripePaymentsProvider) -> PaymentIntentInfo:
    return await provider.create_payment_intent(
        amount_minor=64998,
        customer_id="cus_1",
        payment_method_id="pm_1",
        idempotency_key="17",
        order_id=5,
        proposal_id=17,
    )


async def test_create_payment_intent(
    fake: FakeClient, provider: StripePaymentsProvider
) -> None:
    fake.results["payment_intents.create"] = pi_object("succeeded")

    result = await pay(provider)

    assert result == PaymentIntentInfo(
        id="pi_1", status="succeeded", client_secret=None
    )
    [(name, args, kwargs)] = fake.calls
    assert name == "payment_intents.create"
    assert kwargs["params"] == {
        "amount": 64998,
        "currency": "ron",
        "customer": "cus_1",
        "payment_method": "pm_1",
        "confirm": True,
        "automatic_payment_methods": {"enabled": True, "allow_redirects": "never"},
        "metadata": {"order_id": "5", "proposal_id": "17"},
    }
    assert "off_session" not in kwargs["params"]
    assert kwargs["options"] == {"idempotency_key": "17"}


async def test_3ds_keeps_the_client_secret(
    fake: FakeClient, provider: StripePaymentsProvider
) -> None:
    fake.results["payment_intents.create"] = pi_object("requires_action")

    result = await pay(provider)

    assert result.client_secret == "pi_1_secret_x"


async def test_card_error_is_a_decline(
    fake: FakeClient, provider: StripePaymentsProvider
) -> None:
    fake.fail_with = stripe.CardError(  # type: ignore[no-untyped-call]
        "Your card was declined. pi_secret_leak", None, "card_declined"
    )

    with pytest.raises(PaymentDeclined) as caught:
        await pay(provider)

    assert "leak" not in str(caught.value)
