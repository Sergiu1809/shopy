"""Migration 0004 details the column lists in test_schema don't cover (GH-20 N5, N1).

The `channel` and `role` CHECKs, the messages index, the widened usage_ledger CHECK
(written by hand: Alembic does not compare CHECKs, so the drift test cannot see it;
PATTERN-020), the cascade from users, and the migration path from and to 0003. Most
tests run in the rolled-back `session`; a statement expected to fail comes last in its
test. The migration paths use `fresh_db_url`.
"""

from __future__ import annotations

from typing import Any

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import alembic_config, fetch

OPERATION_CHECK = (
    "CHECK ((operation = ANY (ARRAY['embedding'::text, 'llm_input'::text,"
    " 'llm_output'::text])))"
)
OPERATION_CHECK_0003 = "CHECK ((operation = 'embedding'::text))"
MESSAGES_INDEX = "USING btree (conversation_id, created_at)"


async def scalar(session: AsyncSession, sql: str, **params: Any) -> Any:
    return (await session.execute(text(sql), params)).scalar_one()


async def make_user(session: AsyncSession, email: str = "ana@example.ro") -> int:
    return int(
        await scalar(
            session,
            "INSERT INTO users (email, password_hash) VALUES (:email, 'h')"
            " RETURNING id",
            email=email,
        )
    )


async def make_conversation(
    session: AsyncSession, user_id: int, channel: str = "text"
) -> int:
    return int(
        await scalar(
            session,
            "INSERT INTO conversations (user_id, channel) VALUES (:user_id, :channel)"
            " RETURNING id",
            user_id=user_id,
            channel=channel,
        )
    )


async def make_message(
    session: AsyncSession, conversation_id: int, role: str = "user"
) -> int:
    return int(
        await scalar(
            session,
            "INSERT INTO messages (conversation_id, role, content)"
            " VALUES (:conversation_id, :role, 'Salut') RETURNING id",
            conversation_id=conversation_id,
            role=role,
        )
    )


async def insert_ledger(session: AsyncSession, operation: str) -> int:
    return int(
        await scalar(
            session,
            "INSERT INTO usage_ledger (provider, operation, units, estimated_cost_eur)"
            " VALUES ('anthropic', :operation, 10, 0.00000920) RETURNING id",
            operation=operation,
        )
    )


async def constraint_definition(session: AsyncSession, name: str) -> str:
    return str(
        await scalar(
            session,
            "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c"
            " JOIN pg_namespace ns ON ns.oid = c.connamespace"
            " WHERE ns.nspname = 'public' AND c.conname = :name",
            name=name,
        )
    )


# --- CHECKs (N5) ----------------------------------------------------------------------


@pytest.mark.parametrize("channel", ["voice", "text"])
async def test_check_channel_accepts_voice_and_text(
    session: AsyncSession, channel: str
) -> None:
    user_id = await make_user(session)

    conversation_id = await make_conversation(session, user_id, channel)

    row = (
        await session.execute(
            text(
                "SELECT channel, started_at IS NOT NULL AS started, ended_at"
                " FROM conversations WHERE id = :id"
            ),
            {"id": conversation_id},
        )
    ).one()
    assert (row.channel, row.started, row.ended_at) == (channel, True, None)


@pytest.mark.parametrize("channel", ["Text", "VOICE", "chat", ""])
async def test_check_channel_refuses_others(
    session: AsyncSession, channel: str
) -> None:
    user_id = await make_user(session)

    with pytest.raises(IntegrityError, match="ck_conversations_channel"):
        await make_conversation(session, user_id, channel)


async def test_check_channel_has_no_default(session: AsyncSession) -> None:
    user_id = await make_user(session)

    with pytest.raises(IntegrityError, match="channel"):
        await session.execute(
            text("INSERT INTO conversations (user_id) VALUES (:user_id)"),
            {"user_id": user_id},
        )


@pytest.mark.parametrize("role", ["user", "assistant", "tool"])
async def test_check_role_accepts_user_assistant_tool(
    session: AsyncSession, role: str
) -> None:
    conversation_id = await make_conversation(session, await make_user(session))

    message_id = await make_message(session, conversation_id, role)

    row = (
        await session.execute(
            text(
                "SELECT role, content, tool_name, transcript_audio_ms,"
                " created_at IS NOT NULL AS created FROM messages WHERE id = :id"
            ),
            {"id": message_id},
        )
    ).one()
    assert tuple(row) == (role, "Salut", None, None, True)


@pytest.mark.parametrize("role", ["system", "User", "developer", ""])
async def test_check_role_refuses_others(session: AsyncSession, role: str) -> None:
    conversation_id = await make_conversation(session, await make_user(session))

    with pytest.raises(IntegrityError, match="ck_messages_role"):
        await make_message(session, conversation_id, role)


async def test_tool_rows_and_voice_lengths_are_stored(session: AsyncSession) -> None:
    conversation_id = await make_conversation(
        session, await make_user(session), "voice"
    )

    await session.execute(
        text(
            "INSERT INTO messages (conversation_id, role, content, tool_name,"
            " transcript_audio_ms) VALUES (:c, 'tool', '{\"ok\": true}',"
            " 'get_product', NULL), (:c, 'user', 'Vreau un hanorac', NULL, 2350)"
        ),
        {"c": conversation_id},
    )

    rows = (
        await session.execute(
            text(
                "SELECT role, tool_name, transcript_audio_ms FROM messages"
                " WHERE conversation_id = :c ORDER BY id"
            ),
            {"c": conversation_id},
        )
    ).all()
    assert [tuple(r) for r in rows] == [
        ("tool", "get_product", None),
        ("user", None, 2350),
    ]


# --- the messages index (N5) ----------------------------------------------------------


async def test_messages_index(session: AsyncSession) -> None:
    result = await session.execute(
        text(
            "SELECT ix.relname AS name, i.indisunique,"
            " pg_get_indexdef(i.indexrelid) AS definition"
            " FROM pg_index i JOIN pg_class ix ON ix.oid = i.indexrelid"
            " WHERE i.indrelid = CAST('public.messages' AS regclass)"
            " AND NOT i.indisprimary"
        )
    )
    indexes = list(result.all())

    # One index: (conversation_id, created_at); it also serves the foreign key.
    assert len(indexes) == 1, indexes
    [index] = indexes
    assert index.name.startswith("ix_messages_")
    assert not index.indisunique
    assert index.definition.endswith(MESSAGES_INDEX), index.definition


async def test_conversations_user_id_index(session: AsyncSession) -> None:
    definition = await scalar(
        session,
        "SELECT pg_get_indexdef(CAST('public.ix_conversations_user_id' AS regclass))",
    )

    assert definition.endswith("USING btree (user_id)"), definition


# --- the ledger CHECK, widened by hand (N1, PATTERN-020) ------------------------------


def test_operation_check_definition(
    fresh_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # GH-51: pinned at 0004; 0011 widens it (head pinned in test_stt.py).
    upgrade(fresh_db_url, monkeypatch, "0004")

    assert operation_check(fresh_db_url) == OPERATION_CHECK


@pytest.mark.parametrize("operation", ["llm_input", "llm_output"])
async def test_llm_operations_accepted(session: AsyncSession, operation: str) -> None:
    row_id = await insert_ledger(session, operation)

    assert row_id > 0


# --- cascade (N5) ---------------------------------------------------------------------


async def test_user_delete_cascades(session: AsyncSession) -> None:
    gone = await make_user(session, "gone@example.ro")
    kept = await make_user(session, "kept@example.ro")
    for user_id in (gone, kept):
        for channel in ("text", "voice"):
            conversation_id = await make_conversation(session, user_id, channel)
            await make_message(session, conversation_id, "user")
            await make_message(session, conversation_id, "assistant")

    await session.execute(text("DELETE FROM users WHERE id = :id"), {"id": gone})

    owners = await session.execute(
        text("SELECT DISTINCT user_id FROM conversations ORDER BY user_id")
    )
    assert [r.user_id for r in owners] == [kept]
    count = await scalar(
        session,
        "SELECT count(*) FROM messages m JOIN conversations c"
        " ON c.id = m.conversation_id WHERE c.user_id = :id",
        id=kept,
    )
    assert count == 4
    assert await scalar(session, "SELECT count(*) FROM messages") == 4


async def test_conversation_delete_cascades_to_messages(session: AsyncSession) -> None:
    conversation_id = await make_conversation(session, await make_user(session))
    await make_message(session, conversation_id)

    await session.execute(
        text("DELETE FROM conversations WHERE id = :id"), {"id": conversation_id}
    )

    assert await scalar(session, "SELECT count(*) FROM messages") == 0


# --- the migration path (fresh databases) ---------------------------------------------


def upgrade(url: str, monkeypatch: pytest.MonkeyPatch, target: str = "head") -> None:
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(alembic_config(), target)


def tables(url: str) -> set[str]:
    rows = fetch(
        url,
        "SELECT table_name FROM information_schema.tables"
        " WHERE table_schema = 'public' AND table_type = 'BASE TABLE'",
    )
    return {row.table_name for row in rows}


def operation_check(url: str) -> str:
    [row] = fetch(
        url,
        "SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint"
        " WHERE conname = 'ck_usage_ledger_operation'",
    )
    return str(row.definition)


def version(url: str) -> list[str]:
    return [
        r.version_num for r in fetch(url, "SELECT version_num FROM alembic_version")
    ]


def insert_ledger_sql(operation: str) -> str:
    return (
        "INSERT INTO usage_ledger (provider, operation, units, estimated_cost_eur)"
        f" VALUES ('openai', '{operation}', 12, 0.00000024)"
    )


def test_upgrade_from_0003_keeps_rows(
    fresh_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    upgrade(fresh_db_url, monkeypatch, "0003")
    assert operation_check(fresh_db_url) == OPERATION_CHECK_0003
    fetch(fresh_db_url, insert_ledger_sql("embedding"))

    upgrade(fresh_db_url, monkeypatch, "0004")

    assert version(fresh_db_url) == ["0004"]
    assert {"conversations", "messages"} <= tables(fresh_db_url)
    assert operation_check(fresh_db_url) == OPERATION_CHECK
    rows = fetch(
        fresh_db_url,
        "SELECT provider, operation, units, estimated_cost_eur FROM usage_ledger",
    )
    assert [(r.provider, r.operation, r.units) for r in rows] == [
        ("openai", "embedding", 12)
    ]
    fetch(fresh_db_url, insert_ledger_sql("llm_input"))


def test_downgrade_to_0003(fresh_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    upgrade(fresh_db_url, monkeypatch, "0004")
    assert version(fresh_db_url) == ["0004"]
    fetch(fresh_db_url, insert_ledger_sql("embedding"))

    command.downgrade(alembic_config(), "0003")

    assert version(fresh_db_url) == ["0003"]
    assert {"conversations", "messages"}.isdisjoint(tables(fresh_db_url))
    assert operation_check(fresh_db_url) == OPERATION_CHECK_0003
    assert len(fetch(fresh_db_url, "SELECT id FROM usage_ledger")) == 1
    with pytest.raises(IntegrityError, match="ck_usage_ledger_operation"):
        fetch(fresh_db_url, insert_ledger_sql("llm_input"))


def test_downgrade_refuses_with_llm_rows(
    fresh_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A8: cost history is never deleted silently; the downgrade fails instead."""
    upgrade(fresh_db_url, monkeypatch, "0004")
    fetch(fresh_db_url, insert_ledger_sql("llm_output"))

    with pytest.raises(DBAPIError, match="ck_usage_ledger_operation"):
        command.downgrade(alembic_config(), "0003")

    assert version(fresh_db_url) == ["0004"]
    rows = fetch(fresh_db_url, "SELECT operation FROM usage_ledger")
    assert [r.operation for r in rows] == ["llm_output"]
