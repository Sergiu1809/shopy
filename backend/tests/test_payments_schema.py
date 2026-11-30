"""Migration 0005: `payment_methods` and its constraints (GH-33; brief §8, D-016).

Only the Stripe id, brand, last4 and expiry are stored; one primary per user; a
payment method id belongs to one row.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import alembic_config, fetch

INSERT = text(
    "INSERT INTO payment_methods (user_id, stripe_payment_method_id, brand, last4,"
    " exp_month, exp_year, is_primary)"
    " VALUES (:u, :pm, 'visa', :last4, :month, 2030, :primary)"
)


async def insert(
    session: AsyncSession,
    user_id: int,
    pm: str = "pm_1",
    last4: str = "4242",
    month: int = 12,
    primary: bool = False,
) -> None:
    async with session.begin_nested():
        await session.execute(
            INSERT,
            {
                "u": user_id,
                "pm": pm,
                "last4": last4,
                "month": month,
                "primary": primary,
            },
        )


async def test_valid_rows(session: AsyncSession, make_user: Callable[..., Any]) -> None:
    user = await make_user()
    await insert(session, user.id, "pm_1", primary=True)
    await insert(session, user.id, "pm_2")
    count = await session.execute(text("SELECT count(*) FROM payment_methods"))
    assert count.scalar_one() == 2


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"last4": "424"}, "ck_payment_methods_last4"),
        ({"last4": "42a2"}, "ck_payment_methods_last4"),
        ({"month": 0}, "ck_payment_methods_exp_month"),
        ({"month": 13}, "ck_payment_methods_exp_month"),
    ],
)
async def test_checks(
    values: dict[str, Any],
    constraint: str,
    session: AsyncSession,
    make_user: Callable[..., Any],
) -> None:
    user = await make_user()
    with pytest.raises(IntegrityError, match=constraint):
        await insert(session, user.id, **values)


async def test_one_primary_per_user(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ana = await make_user("ana@example.ro")
    ion = await make_user("ion@example.ro")
    await insert(session, ana.id, "pm_1", primary=True)
    await insert(session, ion.id, "pm_2", primary=True)
    with pytest.raises(IntegrityError, match="uq_payment_methods_user_id_primary"):
        await insert(session, ana.id, "pm_3", primary=True)


async def test_payment_method_id_unique(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ana = await make_user("ana@example.ro")
    ion = await make_user("ion@example.ro")
    await insert(session, ana.id, "pm_1")
    with pytest.raises(IntegrityError, match="stripe_payment_method_id"):
        await insert(session, ion.id, "pm_1")


async def test_user_delete_cascades(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    user = await make_user()
    await insert(session, user.id)
    await session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
    count = await session.execute(text("SELECT count(*) FROM payment_methods"))
    assert count.scalar_one() == 0


def test_round_trip_0004(fresh_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", fresh_db_url)
    command.upgrade(alembic_config(), "head")
    assert (
        fetch(fresh_db_url, "SELECT version_num FROM alembic_version")[0][0] == "0005"
    )

    command.downgrade(alembic_config(), "0004")

    tables = {
        r.table_name
        for r in fetch(
            fresh_db_url,
            "SELECT table_name FROM information_schema.tables"
            " WHERE table_schema = 'public'",
        )
    }
    assert "payment_methods" not in tables
    assert "users" in tables
