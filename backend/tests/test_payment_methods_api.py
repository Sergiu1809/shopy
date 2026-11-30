"""`/me/payment-methods` (GH-33 A1, A2, A6, A7; D-016, C-001, PATTERN-012) and brief
tests 16 and 17 for cards.

Stripe is a stub on `app.state.payments` (the `payments` fixture). The card is saved
from Stripe's own SetupIntent data, never from the client's: only the id, brand,
last4 and expiry are stored, and the list never shows a Stripe id.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.payments import CardInfo, PaymentsError, SetupIntentCard
from tests.conftest import assert_error
from tests.stubs import StubPaymentsProvider

URL = "/me/payment-methods"
OUT_KEYS = {"id", "brand", "last4", "exp_month", "exp_year", "is_primary"}


def card(n: int = 1, brand: str = "visa", last4: str = "4242") -> CardInfo:
    return CardInfo(
        payment_method_id=f"pm_test{n}",
        brand=brand,
        last4=last4,
        exp_month=12,
        exp_year=2034,
    )


def succeeded(customer: str, n: int = 1, **values: Any) -> SetupIntentCard:
    return SetupIntentCard(
        status="succeeded", customer_id=customer, card=card(n, **values)
    )


async def customer_id(session: AsyncSession, user_id: int) -> str | None:
    row = await session.execute(
        text("SELECT stripe_customer_id FROM users WHERE id = :id"), {"id": user_id}
    )
    value: str | None = row.scalar_one()
    return value


async def cards(session: AsyncSession, user_id: int) -> list[tuple[Any, ...]]:
    rows = await session.execute(
        text(
            "SELECT stripe_payment_method_id, brand, last4, exp_month, exp_year,"
            " is_primary FROM payment_methods WHERE user_id = :u ORDER BY id"
        ),
        {"u": user_id},
    )
    return [tuple(r) for r in rows]


async def save(
    client: AsyncClient,
    payments: StubPaymentsProvider,
    headers: dict[str, str],
    customer: str,
    n: int,
) -> Any:
    seti = f"seti_saved{n}"
    payments.setup_intents[seti] = succeeded(customer, n)
    response = await client.post(URL, json={"setup_intent_id": seti}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def user_with_customer(
    make_user: Callable[..., Any], email: str = "ana@example.ro", cus: str = "cus_ana"
) -> Any:
    return await make_user(email, stripe_customer_id=cus)


# --- setup-intent -------------------------------------------------------------------


async def test_setup_intent_creates_customer_once(
    client: AsyncClient,
    session: AsyncSession,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    headers = auth_header(user)

    first = await client.post(f"{URL}/setup-intent", headers=headers)
    second = await client.post(f"{URL}/setup-intent", headers=headers)

    assert first.status_code == 200, first.text
    assert first.json() == {"client_secret": "seti_test1_secret_stub"}
    assert second.json() == {"client_secret": "seti_test2_secret_stub"}
    assert payments.calls == [
        ("create_customer", user.id),
        ("create_setup_intent", "cus_test1"),
        ("create_setup_intent", "cus_test1"),
    ]
    assert await customer_id(session, user.id) == "cus_test1"


async def test_setup_intent_failure_is_502(
    client: AsyncClient,
    session: AsyncSession,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    payments.fail_with = PaymentsError("Stripe request failed.")

    response = await client.post(f"{URL}/setup-intent", headers=auth_header(user))

    assert_error(response, 502, "payments_error")
    assert await customer_id(session, user.id) is None


# --- confirm (save the card) ----------------------------------------------------------


async def test_confirm_saves_card_from_stripe_data(
    client: AsyncClient,
    session: AsyncSession,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await user_with_customer(make_user)
    payments.setup_intents["seti_1"] = succeeded(
        "cus_ana", brand="mastercard", last4="4444"
    )

    response = await client.post(
        URL, json={"setup_intent_id": "seti_1"}, headers=auth_header(user)
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == OUT_KEYS
    assert body["brand"] == "mastercard"
    assert body["last4"] == "4444"
    assert (body["exp_month"], body["exp_year"]) == (12, 2034)
    assert body["is_primary"] is True
    assert await cards(session, user.id) == [
        ("pm_test1", "mastercard", "4444", 12, 2034, True)
    ]


async def test_confirm_is_idempotent(
    client: AsyncClient,
    session: AsyncSession,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await user_with_customer(make_user)
    headers = auth_header(user)
    first = await save(client, payments, headers, "cus_ana", 1)

    again = await client.post(
        URL, json={"setup_intent_id": "seti_saved1"}, headers=headers
    )

    assert again.status_code == 200, again.text
    assert again.json() == first
    assert len(await cards(session, user.id)) == 1


async def test_second_card_is_not_primary(
    client: AsyncClient,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    headers = auth_header(await user_with_customer(make_user))
    first = await save(client, payments, headers, "cus_ana", 1)
    second = await save(client, payments, headers, "cus_ana", 2)
    assert (first["is_primary"], second["is_primary"]) == (True, False)


@pytest.mark.parametrize(
    "intent",
    [
        SetupIntentCard(
            status="requires_payment_method", customer_id="cus_ana", card=None
        ),
        SetupIntentCard(status="processing", customer_id="cus_ana", card=card()),
        SetupIntentCard(status="succeeded", customer_id="cus_ana", card=None),
    ],
    ids=["requires_payment_method", "processing", "no-card"],
)
async def test_confirm_unsucceeded_is_409(
    intent: SetupIntentCard,
    client: AsyncClient,
    session: AsyncSession,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await user_with_customer(make_user)
    payments.setup_intents["seti_1"] = intent

    response = await client.post(
        URL, json={"setup_intent_id": "seti_1"}, headers=auth_header(user)
    )

    assert_error(response, 409, "setup_not_succeeded")
    assert await cards(session, user.id) == []


async def test_confirm_without_customer_is_404(
    client: AsyncClient,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    payments.setup_intents["seti_1"] = succeeded("cus_someone")

    response = await client.post(
        URL, json={"setup_intent_id": "seti_1"}, headers=auth_header(user)
    )

    assert_error(response, 404, "not_found")


async def test_confirm_stripe_failure_is_502(
    client: AsyncClient,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await user_with_customer(make_user)
    response = await client.post(
        URL, json={"setup_intent_id": "seti_unknown"}, headers=auth_header(user)
    )
    assert_error(response, 502, "payments_error")


# --- list, primary, delete ----------------------------------------------------------


async def test_list_hides_stripe_ids(
    client: AsyncClient,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    headers = auth_header(await user_with_customer(make_user))
    first = await save(client, payments, headers, "cus_ana", 1)
    second = await save(client, payments, headers, "cus_ana", 2)

    response = await client.get(URL, headers=headers)

    assert response.status_code == 200
    assert response.json() == [first, second]
    assert "pm_" not in response.text
    assert "cus_" not in response.text


async def test_list_works_without_provider(
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    response = await client.get(URL, headers=auth_header(await make_user()))
    assert response.status_code == 200
    assert response.json() == []


async def test_set_primary(
    client: AsyncClient,
    session: AsyncSession,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await user_with_customer(make_user)
    headers = auth_header(user)
    await save(client, payments, headers, "cus_ana", 1)
    second = await save(client, payments, headers, "cus_ana", 2)

    response = await client.post(f"{URL}/{second['id']}/primary", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json() == {**second, "is_primary": True}
    assert [c[5] for c in await cards(session, user.id)] == [False, True]


async def test_delete_detaches_and_promotes(
    client: AsyncClient,
    session: AsyncSession,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await user_with_customer(make_user)
    headers = auth_header(user)
    first = await save(client, payments, headers, "cus_ana", 1)
    await save(client, payments, headers, "cus_ana", 2)
    await save(client, payments, headers, "cus_ana", 3)

    response = await client.delete(f"{URL}/{first['id']}", headers=headers)

    assert response.status_code == 204, response.text
    assert payments.calls[-1] == ("detach", "pm_test1")
    assert [(c[0], c[5]) for c in await cards(session, user.id)] == [
        ("pm_test2", True),
        ("pm_test3", False),
    ]


async def test_delete_stripe_failure_keeps_row(
    client: AsyncClient,
    session: AsyncSession,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await user_with_customer(make_user)
    headers = auth_header(user)
    first = await save(client, payments, headers, "cus_ana", 1)
    payments.fail_with = PaymentsError("Stripe request failed.")

    response = await client.delete(f"{URL}/{first['id']}", headers=headers)

    assert_error(response, 502, "payments_error")
    assert len(await cards(session, user.id)) == 1


# --- no provider ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", f"{URL}/setup-intent", None),
        ("POST", URL, {"setup_intent_id": "seti_1"}),
    ],
)
async def test_without_provider_is_503(
    method: str,
    path: str,
    body: Any,
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    headers = auth_header(await make_user())
    response = await client.request(method, path, json=body, headers=headers)
    assert_error(response, 503, "payments_unavailable")


async def test_delete_without_provider_is_503_and_keeps_row(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await user_with_customer(make_user)
    await session.execute(
        text(
            "INSERT INTO payment_methods (user_id, stripe_payment_method_id, brand,"
            " last4, exp_month, exp_year, is_primary)"
            " VALUES (:u, 'pm_x', 'visa', '4242', 1, 2030, true)"
        ),
        {"u": user.id},
    )
    pm_id = (await session.execute(text("SELECT id FROM payment_methods"))).scalar_one()

    response = await client.delete(f"{URL}/{pm_id}", headers=auth_header(user))

    assert_error(response, 503, "payments_unavailable")
    assert len(await cards(session, user.id)) == 1


# --- test 16: another customer's cards and SetupIntents ------------------------------


async def test_16_other_users_cards_are_not_found(
    client: AsyncClient,
    session: AsyncSession,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    owner = await user_with_customer(make_user)
    other = await user_with_customer(make_user, "ion@example.ro", "cus_ion")
    owned = await save(client, payments, auth_header(owner), "cus_ana", 1)
    headers = auth_header(other)

    assert (await client.get(URL, headers=headers)).json() == []
    assert_error(
        await client.post(f"{URL}/{owned['id']}/primary", headers=headers),
        404,
        "not_found",
    )
    assert_error(
        await client.delete(f"{URL}/{owned['id']}", headers=headers), 404, "not_found"
    )
    assert "detach" not in payments.names()
    assert len(await cards(session, owner.id)) == 1


async def test_16_another_customers_setup_intent_is_not_saved(
    client: AsyncClient,
    session: AsyncSession,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    await user_with_customer(make_user)
    thief = await user_with_customer(make_user, "ion@example.ro", "cus_ion")
    payments.setup_intents["seti_ana"] = succeeded("cus_ana")

    response = await client.post(
        URL, json={"setup_intent_id": "seti_ana"}, headers=auth_header(thief)
    )

    assert_error(response, 404, "not_found")
    assert await cards(session, thief.id) == []


# --- test 17: invalid input -------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"setup_intent_id": ""},
        {"setup_intent_id": 12},
        {"setup_intent_id": "pm_card_visa"},
        {"setup_intent_id": "seti_" + "a" * 300},
        {"setup_intent_id": "seti_1", "brand": "visa"},
    ],
    ids=["missing", "empty", "number", "not-seti", "too-long", "extra"],
)
async def test_17_confirm_rejects_invalid_input(
    body: dict[str, Any],
    client: AsyncClient,
    payments: StubPaymentsProvider,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await user_with_customer(make_user)
    response = await client.post(URL, json=body, headers=auth_header(user))
    assert_error(response, 422, "validation_error", fields=True)
    assert payments.calls == []


@pytest.mark.parametrize("path", [f"{URL}/abc/primary", f"{URL}/abc"])
async def test_17_non_integer_id_is_422(
    path: str,
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    headers = auth_header(await make_user())
    method = "POST" if path.endswith("primary") else "DELETE"
    response = await client.request(method, path, headers=headers)
    assert_error(response, 422, "validation_error", fields=True)
