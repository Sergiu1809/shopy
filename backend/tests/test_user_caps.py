"""The per-user cap and the utterance check (GH-20 B3, A7; D-019, PATTERN-011).

A message is one customer utterance: a `messages` row with role `user`, counted per
UTC day across all the user's conversations. Parsing is pure; the count and
`check_utterance_caps` run on a committed database per test (`indexing_db`), with
messages written in plain SQL (GH-21 writes them later). No provider is involved:
the check runs before any paid call. Brief test 22 per user: `test_22_per_user_cap`.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.metered import LimitReached, check_utterance_caps
from app.usage.ledger import (
    DEFAULT_USER_DAILY_MESSAGE_CAP,
    USER_MESSAGE_CAP_VARIABLE,
    ConfigError,
    user_daily_message_cap,
    user_messages_today,
)
from tests.indexing_data import add_ledger, ledger_rows
from tests.llm_data import (
    CAP,
    LIMIT_TEXT,
    LLM_ENV,
    START_OF_DAY,
    USER_CAP,
    add_messages,
    llm_env,
    make_conversation,
    make_user,
    message_count,
)

Sessionmaker = async_sessionmaker[AsyncSession]


# --- USER_DAILY_MESSAGE_CAP (pure) ----------------------------------------------------


def test_cap_constants() -> None:
    assert USER_MESSAGE_CAP_VARIABLE == USER_CAP == "USER_DAILY_MESSAGE_CAP"
    assert DEFAULT_USER_DAILY_MESSAGE_CAP == 100  # D-019


@pytest.mark.parametrize("env", [{}, {USER_CAP: ""}], ids=["unset", "empty"])
def test_cap_defaults_to_100(env: dict[str, str]) -> None:
    assert user_daily_message_cap(env) == 100


@pytest.mark.parametrize(("value", "cap"), [("5", 5), ("0", 0), ("250", 250)])
def test_cap_is_read_as_digits(value: str, cap: int) -> None:
    result = user_daily_message_cap({USER_CAP: value})

    assert isinstance(result, int)
    assert result == cap


@pytest.mark.parametrize("value", ["-1", "1.5", "abc", " 5x", "1e2", "NaN"])
def test_cap_invalid_fails_closed(value: str) -> None:
    with pytest.raises(ConfigError) as raised:
        user_daily_message_cap({USER_CAP: value})

    assert str(raised.value) == f"{USER_CAP} is invalid"  # never the value


# --- the count (committed DB) ---------------------------------------------------------


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def user_id(sm: Sessionmaker) -> int:
    return await make_user(sm)


async def count(sm: Sessionmaker, user_id: int) -> int:
    async with sm() as session:
        return int(await user_messages_today(session, user_id))


async def test_count_no_messages(sm: Sessionmaker, user_id: int) -> None:
    assert await count(sm, user_id) == 0


async def test_count_only_role_user(sm: Sessionmaker, user_id: int) -> None:
    conversation = await make_conversation(sm, user_id)
    await add_messages(sm, conversation, 2, role="user")
    await add_messages(sm, conversation, 3, role="assistant")
    await add_messages(sm, conversation, 4, role="tool")

    assert await count(sm, user_id) == 2


async def test_count_across_conversations_and_channels(
    sm: Sessionmaker, user_id: int
) -> None:
    text_chat = await make_conversation(sm, user_id, "text")
    voice_chat = await make_conversation(sm, user_id, "voice")
    ended = await make_conversation(sm, user_id, "text")
    await add_messages(sm, text_chat, 2)
    await add_messages(sm, voice_chat, 3)
    await add_messages(sm, ended, 1)

    assert await count(sm, user_id) == 6


async def test_count_excludes_other_users(sm: Sessionmaker, user_id: int) -> None:
    other = await make_user(sm, "other@example.ro")
    await add_messages(sm, await make_conversation(sm, other), 7)
    await add_messages(sm, await make_conversation(sm, user_id), 2)

    assert await count(sm, user_id) == 2
    assert await count(sm, other) == 7


async def test_count_utc_day_boundary(sm: Sessionmaker, user_id: int) -> None:
    conversation = await make_conversation(sm, user_id)
    await add_messages(
        sm, conversation, 4, created_at_sql=f"{START_OF_DAY} - interval '1 second'"
    )
    await add_messages(sm, conversation, 3, created_at_sql=START_OF_DAY)

    assert await count(sm, user_id) == 3


# --- check_utterance_caps: brief test 22 per user (B3) --------------------------------


async def check(
    sm: Sessionmaker, user_id: int, env: dict[str, str] = LLM_ENV
) -> LimitReached | None:
    return await check_utterance_caps(sm, user_id=user_id, env=env)


async def test_22_per_user_cap(sm: Sessionmaker, user_id: int) -> None:
    conversation = await make_conversation(sm, user_id)
    await add_messages(sm, conversation, 99)

    # With 99 stored, the 100th utterance passes.
    assert await check(sm, user_id) is None

    await add_messages(sm, conversation, 1)

    # With 100 stored, the 101st gets the limit text.
    limit = await check(sm, user_id)
    assert isinstance(limit, LimitReached)
    assert limit.text == LIMIT_TEXT
    # The check writes nothing: GH-21 stores the utterance and the reply.
    assert await message_count(sm) == 100
    assert await ledger_rows(sm) == []


async def test_per_user_cap_counts_only_this_user(
    sm: Sessionmaker, user_id: int
) -> None:
    other = await make_user(sm, "other@example.ro")
    await add_messages(sm, await make_conversation(sm, other), 100)

    assert await check(sm, user_id) is None
    assert isinstance(await check(sm, other), LimitReached)


async def test_per_user_cap_ignores_yesterday(sm: Sessionmaker, user_id: int) -> None:
    await add_messages(
        sm,
        await make_conversation(sm, user_id),
        150,
        created_at_sql=f"{START_OF_DAY} - interval '1 second'",
    )

    assert await check(sm, user_id) is None


async def test_per_user_cap_ignores_assistant_and_tool_rows(
    sm: Sessionmaker, user_id: int
) -> None:
    conversation = await make_conversation(sm, user_id)
    await add_messages(sm, conversation, 99, role="user")
    await add_messages(sm, conversation, 150, role="assistant")
    await add_messages(sm, conversation, 150, role="tool")

    assert await check(sm, user_id) is None


@pytest.mark.parametrize(
    ("cap", "stored", "limited"), [("5", 4, False), ("5", 5, True)]
)
async def test_per_user_cap_from_env(
    sm: Sessionmaker, user_id: int, cap: str, stored: int, limited: bool
) -> None:
    await add_messages(sm, await make_conversation(sm, user_id), stored)

    found = await check(sm, user_id, llm_env(**{USER_CAP: cap}))

    assert isinstance(found, LimitReached) is limited
    assert (found is None) is not limited


async def test_per_user_cap_zero_blocks_every_message(
    sm: Sessionmaker, user_id: int
) -> None:
    limit = await check(sm, user_id, llm_env(**{USER_CAP: "0"}))

    assert isinstance(limit, LimitReached)
    assert limit.text == LIMIT_TEXT


async def test_utterance_check_global_cap(sm: Sessionmaker, user_id: int) -> None:
    """An over-budget day blocks the utterance too (before STT in P5)."""
    await add_ledger(sm, "1")

    limit = await check(sm, user_id)

    assert isinstance(limit, LimitReached)
    assert limit.text == LIMIT_TEXT


async def test_utterance_check_global_cap_from_env(
    sm: Sessionmaker, user_id: int
) -> None:
    await add_ledger(sm, "0.5")

    assert await check(sm, user_id) is None
    assert isinstance(await check(sm, user_id, llm_env(**{CAP: "0.5"})), LimitReached)


async def test_utterance_check_global_ignores_yesterday(
    sm: Sessionmaker, user_id: int
) -> None:
    await add_ledger(sm, "5", created_at_sql=f"{START_OF_DAY} - interval '1 second'")

    assert await check(sm, user_id) is None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({USER_CAP: "abc"}, f"{USER_CAP} is invalid"),
        ({USER_CAP: "-1"}, f"{USER_CAP} is invalid"),
        ({CAP: "x"}, f"{CAP} is invalid"),
    ],
)
async def test_utterance_check_invalid_cap_fails_closed(
    sm: Sessionmaker, user_id: int, overrides: dict[str, str], message: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        await check(sm, user_id, llm_env(**overrides))

    assert str(raised.value) == message
