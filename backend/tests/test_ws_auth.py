"""The assistant socket's connect and auth rules (GH-26 B3, N7, A17; C-002,
PATTERN-007).

`Origin` must equal `APP_ORIGIN`, else the handshake is refused with close code 4403
before accept. After accept the first successful message must be `session.start
{access_token}` within the deadline (10 s; monkeypatched to 0.2 s here), else the
socket closes with 4401; a bad token closes it with 4401 at once. The token is
checked once per session. Any signed-in role; several sockets per user.

The socket runs in process on the test's loop (`tests/ws.py`), against a committed
database (`indexing_db`); the LLM and embeddings are stubs (PATTERN-012).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from typing import Any

import jwt
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import assistant
from tests.agent_data import final
from tests.indexing_data import make_shop, rows
from tests.stubs import StubEmbeddingProvider, StubLlmProvider
from tests.tool_data import make_customer
from tests.ws import (
    TURN_ID,
    WsClient,
    connect,
    crafted_token,
    eventually,
    make_admin,
    make_runtime,
    open_session,
    runtime_override,
    start,
    token_for,
    utterance,
)

Sessionmaker = async_sessionmaker[AsyncSession]
DEADLINE_S = 0.2
UNAUTHORIZED = 4401
FORBIDDEN_ORIGIN = 4403
HELLO = "Bună! Cu ce te pot ajuta?"


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    await make_shop(indexing_sessionmaker)
    return indexing_sessionmaker


@pytest.fixture
async def customer(sm: Sessionmaker) -> int:
    return await make_customer(sm)


@pytest.fixture
def llm() -> StubLlmProvider:
    return StubLlmProvider(final(HELLO))


@pytest.fixture
def app(sm: Sessionmaker, llm: StubLlmProvider) -> Iterator[FastAPI]:
    from app.main import app

    with runtime_override(app, make_runtime(sm, llm, StubEmbeddingProvider())):
        yield app


@pytest.fixture
def short_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(assistant, "SESSION_START_TIMEOUT_S", DEADLINE_S)


@pytest.fixture
async def clients() -> AsyncIterator[list[WsClient]]:
    opened: list[WsClient] = []
    yield opened
    for client in opened:
        await client.stop()


async def conversations(sm: Sessionmaker) -> list[Any]:
    return await rows(
        sm, "SELECT user_id, channel, ended_at FROM conversations ORDER BY id"
    )


async def assert_turn_works(client: WsClient) -> None:
    await client.send_json(utterance("Salut"))
    events = await client.receive_until("agent.turn.done")
    assert [e["type"] for e in events] == ["agent.text.delta", "agent.turn.done"]
    assert events[0]["text"] == HELLO
    assert events[-1] == {
        "type": "agent.turn.done",
        "v": 1,
        "turn_id": TURN_ID,
        "status": "completed",
    }


# --- Origin (before accept) -----------------------------------------------------------


@pytest.mark.parametrize(
    "origin",
    [None, "https://evil.test", "http://app.test", "https://app.test.evil.test", ""],
)
async def test_wrong_origin_is_refused_before_accept(
    app: FastAPI, sm: Sessionmaker, clients: list[WsClient], origin: str | None
) -> None:
    client = await connect(app, origin=origin)
    clients.append(client)

    assert not client.accepted
    assert client.close_code == FORBIDDEN_ORIGIN
    assert await conversations(sm) == []


# --- the token ------------------------------------------------------------------------


async def test_valid_customer_session_works(
    app: FastAPI, sm: Sessionmaker, customer: int, clients: list[WsClient]
) -> None:
    client = await open_session(app, customer)
    clients.append(client)

    await assert_turn_works(client)
    [conversation] = await conversations(sm)
    assert conversation.user_id == customer
    assert conversation.channel == "text"


async def test_valid_admin_session_works(
    app: FastAPI, sm: Sessionmaker, clients: list[WsClient]
) -> None:
    admin = await make_admin(sm)
    client = await open_session(app, admin)
    clients.append(client)

    await assert_turn_works(client)


def _bad_tokens(user_id: int) -> dict[str, str]:
    return {
        "garbage": "not-a-jwt",
        "wrong_secret": crafted_token(secret="x" * 48, sub=str(user_id)),
        "refresh_type": crafted_token(sub=str(user_id), type="refresh"),
        "no_sub": crafted_token(sub=None),
        "sub_not_digits": crafted_token(sub="ana"),
        "expired": crafted_token(sub=str(user_id), iat=1_000, exp=2_000),
        "unknown_user": token_for(9_000_000_000),
    }


@pytest.mark.parametrize(
    "kind",
    [
        "garbage",
        "wrong_secret",
        "refresh_type",
        "no_sub",
        "sub_not_digits",
        "expired",
        "unknown_user",
    ],
)
async def test_invalid_token_closes_4401(
    app: FastAPI,
    sm: Sessionmaker,
    customer: int,
    clients: list[WsClient],
    llm: StubLlmProvider,
    kind: str,
) -> None:
    client = await connect(app)
    clients.append(client)
    assert client.accepted

    await client.send_json(start(_bad_tokens(customer)[kind]))

    assert await client.expect_close() == UNAUTHORIZED
    assert await conversations(sm) == []
    assert llm.calls == []


async def test_missing_session_start_closes_4401_at_the_deadline(
    app: FastAPI, sm: Sessionmaker, clients: list[WsClient], short_deadline: None
) -> None:
    client = await connect(app)
    clients.append(client)
    assert client.accepted

    assert await client.expect_close(timeout=5) == UNAUTHORIZED
    assert await conversations(sm) == []


async def test_session_start_without_a_token_is_invalid_then_4401(
    app: FastAPI, sm: Sessionmaker, clients: list[WsClient], short_deadline: None
) -> None:
    """A malformed start is an `invalid_message`; the deadline still runs."""
    client = await connect(app)
    clients.append(client)

    await client.send_json({"type": "session.start", "v": 1})
    error = await client.receive_json()
    assert error["code"] == "invalid_message"

    assert await client.expect_close(timeout=5) == UNAUTHORIZED
    assert await conversations(sm) == []


async def test_before_the_deadline_the_socket_answers_no_session(
    app: FastAPI, sm: Sessionmaker, customer: int, clients: list[WsClient]
) -> None:
    client = await connect(app)
    clients.append(client)

    await client.send_json(utterance("Salut"))
    error = await client.receive_json()
    assert error["type"] == "error"
    assert error["code"] == "no_session"

    # Still open: a session can start afterwards.
    await client.send_json(start(token_for(customer)))
    await assert_turn_works(client)


async def test_the_deadline_needs_a_successful_start(
    app: FastAPI, customer: int, clients: list[WsClient], short_deadline: None
) -> None:
    """Errors before it do not stop the clock."""
    client = await connect(app)
    clients.append(client)

    await client.send_text("not json")
    assert (await client.receive_json())["code"] == "invalid_message"
    await client.send_json(utterance("Salut"))
    assert (await client.receive_json())["code"] == "no_session"

    assert await client.expect_close(timeout=5) == UNAUTHORIZED


async def test_a_started_session_is_not_closed_by_the_deadline(
    app: FastAPI, customer: int, clients: list[WsClient], short_deadline: None
) -> None:
    client = await open_session(app, customer)
    clients.append(client)

    await client.expect_silence(timeout=DEADLINE_S * 3)
    await assert_turn_works(client)


async def test_session_outlives_token(
    app: FastAPI,
    customer: int,
    clients: list[WsClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The token is checked once, at `session.start`: once it is no longer valid
    (here: every later decode fails), the session keeps working."""
    decoded: list[str] = []
    from app.auth.tokens import decode_access_token as real_decode

    def decode_once(token: str) -> int:
        decoded.append(token)
        if len(decoded) > 1:
            raise jwt.ExpiredSignatureError("expired")
        return real_decode(token)

    monkeypatch.setattr(assistant, "decode_access_token", decode_once)
    client = await open_session(app, customer)
    clients.append(client)

    await assert_turn_works(client)
    await client.send_json(utterance("Încă o dată", turn_id=TURN_ID))
    events = await client.receive_until("agent.turn.done")
    assert events[-1]["status"] == "completed"
    assert len(decoded) == 1


async def test_several_sockets_per_user(
    app: FastAPI, sm: Sessionmaker, customer: int, clients: list[WsClient]
) -> None:
    first = await open_session(app, customer)
    second = await open_session(app, customer)
    clients.extend([first, second])

    await assert_turn_works(first)
    await assert_turn_works(second)

    async def two() -> list[Any] | None:
        found = await conversations(sm)
        return found if len(found) == 2 else None

    found = await eventually(two)
    assert [c.user_id for c in found] == [customer, customer]
