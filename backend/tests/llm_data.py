"""Rows and settings for the GH-20 LLM and cap tests, committed on `indexing_db`.

Users, conversations and messages are written with plain SQL (no writer exists in
P3a: GH-21 stores them), so the tests name the columns exactly as migration 0004
does. `created_at_sql` is always a fixed SQL expression of the test, never input.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.indexing_data import ENV, execute, scalar
from tests.stubs import LLM_MODEL

Sessionmaker = async_sessionmaker[AsyncSession]

PRICE_INPUT = "PRICE_ANTHROPIC_INPUT_EUR_PER_1M_TOKENS"
PRICE_OUTPUT = "PRICE_ANTHROPIC_OUTPUT_EUR_PER_1M_TOKENS"
USER_CAP = "USER_DAILY_MESSAGE_CAP"
CAP = "DAILY_COST_CAP_EUR"
LIMIT_TEXT = (
    "Asistentul nu mai poate răspunde astăzi: limita zilnică a fost atinsă."
    " Încearcă din nou mâine."
)
# The start of the current UTC day, as `spent_today_eur` computes it.
START_OF_DAY = "date_trunc('day', now(), 'UTC')"

# The embedding settings plus a complete, valid LLM configuration (placeholders only).
LLM_ENV: dict[str, str] = {
    **ENV,
    "LLM_MODEL": LLM_MODEL,
    "ANTHROPIC_API_KEY": "test-key-not-real",
    PRICE_INPUT: "0.92",
    PRICE_OUTPUT: "4.6",
}


def llm_env(**overrides: str | None) -> dict[str, str]:
    """LLM_ENV with some variables replaced (a value) or removed (None)."""
    result = dict(LLM_ENV)
    for name, value in overrides.items():
        if value is None:
            result.pop(name, None)
        else:
            result[name] = value
    return result


async def scalar_insert(sm: Sessionmaker, sql: str, **params: object) -> int:
    async with sm() as session, session.begin():
        return int((await session.execute(text(sql), params)).scalar_one())


async def make_user(sm: Sessionmaker, email: str = "ana@example.ro") -> int:
    return await scalar_insert(
        sm,
        "INSERT INTO users (email, password_hash) VALUES (:email, 'hash') RETURNING id",
        email=email,
    )


async def make_conversation(
    sm: Sessionmaker, user_id: int, channel: str = "text"
) -> int:
    return await scalar_insert(
        sm,
        "INSERT INTO conversations (user_id, channel) VALUES (:user_id, :channel)"
        " RETURNING id",
        user_id=user_id,
        channel=channel,
    )


async def add_messages(
    sm: Sessionmaker,
    conversation_id: int,
    count: int,
    *,
    role: str = "user",
    created_at_sql: str = "now()",
) -> None:
    """`count` messages of one role in one statement (generate_series)."""
    await execute(
        sm,
        "INSERT INTO messages (conversation_id, role, content, created_at)"
        " SELECT :conversation_id, :role, 'Mesaj ' || n, "
        f"{created_at_sql} FROM generate_series(1, :count) AS n",
        conversation_id=conversation_id,
        role=role,
        count=count,
    )


async def message_count(sm: Sessionmaker) -> int:
    return int(await scalar(sm, "SELECT count(*) FROM messages"))
