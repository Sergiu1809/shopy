"""Migration 0006: `webauthn_credentials` and `webauthn_challenges` (GH-34; brief §8,
§12.5; A1, A2).

A credential id belongs to one row; a challenge's purpose is `register` or
`confirm_proposal`; a challenge value is unique; the migration round-trips to 0005.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import alembic_config, fetch

CREDENTIAL = text(
    "INSERT INTO webauthn_credentials (user_id, credential_id, public_key)"
    " VALUES (:u, :c, :k)"
)
CHALLENGE = text(
    "INSERT INTO webauthn_challenges (user_id, purpose, challenge, expires_at)"
    " VALUES (:u, :p, :c, now() + interval '5 minutes')"
)


async def test_credential_defaults_and_unique_id(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    user = await make_user()
    cred = secrets.token_bytes(16)
    await session.execute(CREDENTIAL, {"u": user.id, "c": cred, "k": b"k"})
    row = (
        await session.execute(
            text("SELECT sign_count, transports, created_at FROM webauthn_credentials")
        )
    ).one()
    assert row.sign_count == 0 and row.transports == [] and row.created_at

    with pytest.raises(IntegrityError, match="uq_webauthn_credentials_credential_id"):
        async with session.begin_nested():
            await session.execute(CREDENTIAL, {"u": user.id, "c": cred, "k": b"k"})


@pytest.mark.parametrize("purpose", ["register", "confirm_proposal"])
async def test_challenge_purposes(
    session: AsyncSession, make_user: Callable[..., Any], purpose: str
) -> None:
    if purpose == "register":
        user = await make_user()
        await session.execute(
            CHALLENGE, {"u": user.id, "p": purpose, "c": secrets.token_bytes(32)}
        )
        return
    # GH-36 (A7, user-approved): a confirm challenge needs its proposal and nonce.
    from tests.test_order_schema import add_proposal, setup

    ids = await setup(session, make_user)
    proposal = await add_proposal(session, ids)
    await session.execute(
        text(
            "INSERT INTO webauthn_challenges (user_id, purpose, challenge,"
            " proposal_id, nonce, expires_at) VALUES (:u, :p, :c, :pr, :n,"
            " now() + interval '5 minutes')"
        ),
        {
            "u": ids["user"],
            "p": purpose,
            "c": secrets.token_bytes(32),
            "pr": proposal,
            "n": secrets.token_bytes(32),
        },
    )


async def test_challenge_purpose_check_and_unique_value(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    user = await make_user()
    with pytest.raises(IntegrityError, match="ck_webauthn_challenges_purpose"):
        async with session.begin_nested():
            await session.execute(
                CHALLENGE, {"u": user.id, "p": "login", "c": secrets.token_bytes(32)}
            )
    value = secrets.token_bytes(32)
    await session.execute(CHALLENGE, {"u": user.id, "p": "register", "c": value})
    with pytest.raises(IntegrityError, match="uq_webauthn_challenges_challenge"):
        async with session.begin_nested():
            await session.execute(
                CHALLENGE, {"u": user.id, "p": "register", "c": value}
            )


def test_round_trip_0005(fresh_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", fresh_db_url)
    command.upgrade(alembic_config(), "0006")
    command.downgrade(alembic_config(), "0005")

    tables = {
        r.table_name
        for r in fetch(
            fresh_db_url,
            "SELECT table_name FROM information_schema.tables"
            " WHERE table_schema = 'public'",
        )
    }
    assert "webauthn_credentials" not in tables
    assert "webauthn_challenges" not in tables
    assert "payment_methods" in tables
    command.upgrade(alembic_config(), "0006")
