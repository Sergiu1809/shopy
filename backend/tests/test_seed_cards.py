"""Seed test cards (GH-33 A8; Q-015, brief §8, PATTERN-012).

Each customer in `users.json` gets a test-mode Stripe Customer and `pm_card_visa`,
only what is missing; without a Stripe test key the step is skipped with a message.
The provider is a stub; `main()` runs only without a key (no Stripe call).
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from seed.schema import USERS_PATH, load_users
from seed.seed import load_cards
from seed.seed import main as seed_main
from tests.conftest import alembic_config, fetch
from tests.stubs import StubPaymentsProvider

USERS = load_users(USERS_PATH)
CUSTOMERS = [u.email for u in USERS.users if u.role == "customer"]
ADMINS = [u.email for u in USERS.users if u.role == "admin"]


async def state(session: AsyncSession) -> dict[str, tuple[str | None, list[Any]]]:
    rows = await session.execute(
        text(
            "SELECT u.email, u.stripe_customer_id,"
            " array_remove(array_agg(p.stripe_payment_method_id ORDER BY p.id), NULL)"
            " AS pms, bool_or(coalesce(p.is_primary, false)) AS primary"
            " FROM users u LEFT JOIN payment_methods p ON p.user_id = u.id"
            " GROUP BY u.id ORDER BY u.id"
        )
    )
    return {r.email: (r.stripe_customer_id, list(r.pms)) for r in rows}


@pytest.fixture
async def seeded_users(make_user: Callable[..., Any]) -> None:
    for user in USERS.users:
        await make_user(user.email, role=user.role)


def test_users_file_has_customers() -> None:
    assert CUSTOMERS and ADMINS


async def test_adds_customer_and_card_per_customer(
    session: AsyncSession, seeded_users: None
) -> None:
    payments = StubPaymentsProvider()

    report = await load_cards(session, USERS, payments)

    result = await state(session)
    for n, email in enumerate(CUSTOMERS, 1):
        assert result[email] == (f"cus_test{n}", [f"pm_test_seed{n}"])
    for email in ADMINS:
        assert result[email] == (None, [])
    assert report == [(email, "card added") for email in CUSTOMERS]
    primaries = await session.execute(
        text("SELECT bool_and(is_primary), min(last4), min(brand) FROM payment_methods")
    )
    assert tuple(primaries.one()) == (True, "4242", "visa")


async def test_rerun_adds_nothing(session: AsyncSession, seeded_users: None) -> None:
    await load_cards(session, USERS, StubPaymentsProvider())
    before = await state(session)
    payments = StubPaymentsProvider()

    report = await load_cards(session, USERS, payments)

    assert payments.calls == []
    assert await state(session) == before
    assert report == [(email, "exists, skipped") for email in CUSTOMERS]


async def test_existing_customer_gets_only_the_card(
    session: AsyncSession, seeded_users: None
) -> None:
    first = CUSTOMERS[0]
    await session.execute(
        text("UPDATE users SET stripe_customer_id = 'cus_existing' WHERE email = :e"),
        {"e": first},
    )
    payments = StubPaymentsProvider()

    await load_cards(session, USERS, payments)

    assert ("attach_test_card", "cus_existing") in payments.calls
    assert payments.names().count("create_customer") == len(CUSTOMERS) - 1
    assert (await state(session))[first][0] == "cus_existing"


async def test_user_with_a_card_is_skipped(
    session: AsyncSession, seeded_users: None
) -> None:
    first = CUSTOMERS[0]
    await session.execute(
        text("UPDATE users SET stripe_customer_id = 'cus_own' WHERE email = :e"),
        {"e": first},
    )
    await session.execute(
        text(
            "INSERT INTO payment_methods (user_id, stripe_payment_method_id, brand,"
            " last4, exp_month, exp_year, is_primary)"
            " SELECT id, 'pm_own', 'visa', '4242', 1, 2030, true FROM users"
            " WHERE email = :e"
        ),
        {"e": first},
    )
    payments = StubPaymentsProvider()

    await load_cards(session, USERS, payments)

    assert "cus_own" not in [arg for _, arg in payments.calls]
    assert (await state(session))[first] == ("cus_own", ["pm_own"])


# --- main(): skipped without a test key, refused with a live key ---------------------


def strong() -> str:
    return f"{secrets.token_hex(6)}Q7"


@pytest.fixture
def db_url(fresh_db_url: str, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("DATABASE_URL", fresh_db_url)
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", strong())
    monkeypatch.setenv("SEED_CUSTOMER_PASSWORD", strong())
    command.upgrade(alembic_config(), "head")
    return fresh_db_url


def test_main_without_key_skips_cards(
    db_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert seed_main() == 0

    out = capsys.readouterr().out
    assert "Stripe cards: skipped" in out
    assert "STRIPE_SECRET_KEY" in out
    assert fetch(db_url, "SELECT count(*) FROM payment_methods")[0][0] == 0


def test_main_with_live_key_refuses(
    db_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_synthetic")

    assert seed_main() == 1

    captured = capsys.readouterr()
    assert "STRIPE_SECRET_KEY" in captured.err
    assert "sk_live_synthetic" not in captured.err + captured.out
    assert fetch(db_url, "SELECT count(*) FROM users")[0][0] == 0
