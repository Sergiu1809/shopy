"""Migration 0008: `order_confirmations` and the confirm challenge columns (GH-36
A6, A7; brief §7, §12.5).

One confirmation row per proposal; `path` is `voice` or `screen_fallback`;
`voice_transcripts` defaults to an empty list; the assertion columns are empty
until the Face ID step. A `confirm_proposal` challenge needs its proposal and
nonce, and goes with its proposal. The migration round-trips to 0007.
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
from tests.test_order_schema import add_proposal, scalar, setup

CONFIRMATION = (
    "INSERT INTO order_confirmations (proposal_id, user_id, path)"
    " VALUES (:p, :u, :path) RETURNING id"
)
CHALLENGE = text(
    "INSERT INTO webauthn_challenges (user_id, purpose, challenge, proposal_id,"
    " nonce, expires_at) VALUES (:u, 'confirm_proposal', :c, :p, :n,"
    " now() + interval '5 minutes')"
)


async def test_confirmation_defaults_and_one_per_proposal(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)
    proposal = await add_proposal(session, ids)
    await scalar(session, CONFIRMATION, p=proposal, u=ids["user"], path="voice")
    row = (
        await session.execute(
            text(
                "SELECT voice_transcripts, signature, authenticator_data,"
                " client_data_json, webauthn_challenge, webauthn_credential_id,"
                " user_verified, confirmed_at, created_at FROM order_confirmations"
            )
        )
    ).one()
    assert row.voice_transcripts == []
    assert row.signature is None and row.authenticator_data is None
    assert row.client_data_json is None and row.webauthn_challenge is None
    assert row.webauthn_credential_id is None and row.user_verified is None
    assert row.confirmed_at is None and row.created_at is not None

    with pytest.raises(IntegrityError, match="uq_order_confirmations_proposal_id"):
        async with session.begin_nested():
            await scalar(session, CONFIRMATION, p=proposal, u=ids["user"], path="voice")


async def test_confirmation_path_check(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)
    proposal = await add_proposal(session, ids)
    with pytest.raises(IntegrityError, match="ck_order_confirmations_path"):
        async with session.begin_nested():
            await scalar(session, CONFIRMATION, p=proposal, u=ids["user"], path="sms")
    await scalar(
        session, CONFIRMATION, p=proposal, u=ids["user"], path="screen_fallback"
    )


async def test_confirm_challenge_needs_proposal_and_nonce(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)
    proposal = await add_proposal(session, ids)
    for p, n in ((None, secrets.token_bytes(32)), (proposal, None)):
        with pytest.raises(IntegrityError, match="ck_webauthn_challenges_confirm"):
            async with session.begin_nested():
                await session.execute(
                    CHALLENGE,
                    {"u": ids["user"], "c": secrets.token_bytes(32), "p": p, "n": n},
                )
    with pytest.raises(IntegrityError, match="fk_webauthn_challenges_proposal_id"):
        async with session.begin_nested():
            await session.execute(
                CHALLENGE,
                {
                    "u": ids["user"],
                    "c": secrets.token_bytes(32),
                    "p": proposal + 999,
                    "n": secrets.token_bytes(32),
                },
            )


async def test_challenge_and_confirmation_go_with_the_proposal(
    session: AsyncSession, make_user: Callable[..., Any]
) -> None:
    ids = await setup(session, make_user)
    proposal = await add_proposal(session, ids)
    await session.execute(
        CHALLENGE,
        {
            "u": ids["user"],
            "c": secrets.token_bytes(32),
            "p": proposal,
            "n": secrets.token_bytes(32),
        },
    )
    await scalar(session, CONFIRMATION, p=proposal, u=ids["user"], path="voice")

    await session.execute(
        text("DELETE FROM order_proposals WHERE id = :p"), {"p": proposal}
    )

    assert await scalar(session, "SELECT count(*) FROM webauthn_challenges") == 0
    assert await scalar(session, "SELECT count(*) FROM order_confirmations") == 0


def test_round_trip_0007(fresh_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", fresh_db_url)
    command.upgrade(alembic_config(), "0008")
    command.downgrade(alembic_config(), "0007")

    tables = {
        r.table_name
        for r in fetch(
            fresh_db_url,
            "SELECT table_name FROM information_schema.tables"
            " WHERE table_schema = 'public'",
        )
    }
    assert "order_confirmations" not in tables
    columns = {
        r.column_name
        for r in fetch(
            fresh_db_url,
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'webauthn_challenges'",
        )
    }
    assert "nonce" not in columns
    command.upgrade(alembic_config(), "0008")
