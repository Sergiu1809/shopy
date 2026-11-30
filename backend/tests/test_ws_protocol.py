"""Protocol v1 of the assistant socket (GH-26 N8, N7, A18, A20; C-002, PATTERN-006).

Every frame is checked in order: binary or more than 4096 bytes of UTF-8 →
`invalid_message`; not a JSON object → `invalid_message`; `v` missing or not 1 →
`unsupported_version`; then the message model (`extra="forbid"`) →
`invalid_message`. An error is `{type: "error", v: 1, turn_id?, code, message}` in
English, never echoing the input, and the socket stays open. One turn at a time.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.agent_data import final
from tests.indexing_data import make_shop
from tests.stubs import StubEmbeddingProvider, StubLlmProvider
from tests.tool_data import make_customer
from tests.ws import (
    TURN_ID,
    TURN_ID_2,
    WsClient,
    cancel,
    make_runtime,
    open_session,
    runtime_override,
    start,
    token_for,
    utterance,
)

Sessionmaker = async_sessionmaker[AsyncSession]
HELLO = "Bună! Cu ce te pot ajuta?"
MARKER = "zqxmarker"  # appears in every invalid input; never in an error
ERROR_KEYS = {"type", "v", "code", "message"}


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    await make_shop(indexing_sessionmaker)
    return indexing_sessionmaker


@pytest.fixture
async def customer(sm: Sessionmaker) -> int:
    return await make_customer(sm)


@pytest.fixture
def gate() -> asyncio.Event:
    event = asyncio.Event()
    event.set()
    return event


@pytest.fixture
def llm(gate: asyncio.Event) -> StubLlmProvider:
    return StubLlmProvider(final(HELLO), gate=gate)


@pytest.fixture
def app(sm: Sessionmaker, llm: StubLlmProvider) -> Iterator[FastAPI]:
    from app.main import app

    with runtime_override(app, make_runtime(sm, llm, StubEmbeddingProvider())):
        yield app


@pytest.fixture
async def client(app: FastAPI, customer: int) -> AsyncIterator[WsClient]:
    opened = await open_session(app, customer)
    try:
        yield opened
    finally:
        await opened.stop()


def assert_error(event: dict[str, Any], code: str) -> None:
    assert event["type"] == "error"
    assert event["v"] == 1
    assert event["code"] == code
    assert isinstance(event["message"], str) and event["message"]
    assert event["message"].isascii()  # English (D-021)
    assert MARKER not in json.dumps(event, ensure_ascii=False)


async def assert_turn_works(client: WsClient, turn_id: str = TURN_ID) -> None:
    await client.send_json(utterance("Salut", turn_id))
    events = await client.receive_until("agent.turn.done")
    assert [e["type"] for e in events] == ["agent.text.delta", "agent.turn.done"]
    assert events[-1]["status"] == "completed"
    assert events[-1]["turn_id"] == turn_id


# --- versions -------------------------------------------------------------------------


@pytest.mark.parametrize("v", ["missing", 2, 0, "1", True, 1.5, None])
async def test_unsupported_version(client: WsClient, v: Any) -> None:
    message: dict[str, Any] = utterance(MARKER)
    if v == "missing":
        del message["v"]
    else:
        message["v"] = v

    await client.send_json(message)

    event = await client.receive_json()
    assert_error(event, "unsupported_version")
    assert set(event) == ERROR_KEYS
    await assert_turn_works(client)


async def test_version_before_the_model(client: WsClient) -> None:
    """An unknown type with a wrong version is a version error (A18 order)."""
    await client.send_json({"type": MARKER, "v": 2})

    assert_error(await client.receive_json(), "unsupported_version")


# --- invalid messages -----------------------------------------------------------------


def _invalid_frames() -> dict[str, Any]:
    good = utterance("Salut")
    return {
        "not_json": f"{{{MARKER}",
        "json_array": json.dumps([MARKER]),
        "json_string": json.dumps(MARKER),
        "unknown_type": json.dumps({"type": MARKER, "v": 1}),
        "no_type": json.dumps({"v": 1, "text": MARKER}),
        "extra_field": json.dumps({**good, MARKER: 1}),
        "extra_field_value": json.dumps({**good, "extra": MARKER}),
        "bad_uuid": json.dumps({**good, "turn_id": MARKER}),
        "uuid_not_string": json.dumps({**good, "turn_id": 12345}),
        "no_turn_id": json.dumps({k: v for k, v in good.items() if k != "turn_id"}),
        "empty_text": json.dumps({**good, "text": ""}),
        "blank_text": json.dumps({**good, "text": "   "}),
        "text_501": json.dumps({**good, "text": MARKER + "a" * 492}),
        "text_not_string": json.dumps({**good, "text": [MARKER]}),
        "cancel_bad_uuid": json.dumps({**cancel(), "turn_id": MARKER}),
        "start_empty_token": json.dumps({**start(""), "x": MARKER}),
        "over_4096_bytes": json.dumps({**good, "text": MARKER + "ă" * 2100}),
    }


@pytest.mark.parametrize("kind", list(_invalid_frames()))
async def test_invalid_message(client: WsClient, kind: str) -> None:
    await client.send_text(_invalid_frames()[kind])

    event = await client.receive_json()
    assert_error(event, "invalid_message")
    assert set(event) == ERROR_KEYS  # no turn_id: nothing of the input comes back
    await assert_turn_works(client)


async def test_binary_frame_is_invalid(client: WsClient) -> None:
    await client.send_bytes(MARKER.encode())

    event = await client.receive_json()
    assert_error(event, "invalid_message")
    assert set(event) == ERROR_KEYS
    await assert_turn_works(client)


def padded(size: int) -> str:
    """A valid utterance padded with JSON whitespace to exactly `size` UTF-8 bytes."""
    frame = json.dumps(utterance("Salută-mă"), ensure_ascii=False)
    padding = size - len(frame.encode())
    assert padding > 0
    return frame + " " * padding


async def test_a_frame_of_4096_bytes_passes(client: WsClient) -> None:
    await client.send_text(padded(4096))

    events = await client.receive_until("agent.turn.done")
    assert events[-1]["status"] == "completed"


async def test_a_frame_over_4096_bytes_is_invalid(
    client: WsClient, llm: StubLlmProvider
) -> None:
    """Otherwise valid, but one byte too long: rejected before parsing."""
    await client.send_text(padded(4097))

    assert_error(await client.receive_json(), "invalid_message")
    assert llm.calls == []


async def test_text_of_500_characters_is_accepted(client: WsClient) -> None:
    await client.send_json(utterance("ă" * 500))

    events = await client.receive_until("agent.turn.done")
    assert events[-1]["status"] == "completed"


async def test_text_is_stripped(client: WsClient, llm: StubLlmProvider) -> None:
    await client.send_json(utterance("  Salut  "))

    await client.receive_until("agent.turn.done")
    assert llm.calls[0].messages[-1] == {"role": "user", "content": "Salut"}


# --- session and turn rules -----------------------------------------------------------


async def test_second_session_start(client: WsClient, customer: int) -> None:
    await client.send_json(start(token_for(customer)))

    event = await client.receive_json()
    assert_error(event, "session_already_started")
    await assert_turn_works(client)


async def test_one_turn_at_a_time(
    client: WsClient, llm: StubLlmProvider, gate: asyncio.Event
) -> None:
    gate.clear()
    await client.send_json(utterance("Salut", TURN_ID))
    await client.send_json(utterance("Încă una", TURN_ID_2))

    event = await client.receive_json()
    assert_error(event, "turn_in_progress")
    assert event["turn_id"] == TURN_ID_2
    assert set(event) == ERROR_KEYS | {"turn_id"}

    gate.set()
    events = await client.receive_until("agent.turn.done")
    assert events[-1]["turn_id"] == TURN_ID
    assert events[-1]["status"] == "completed"
    assert len(llm.calls) == 1
    # The turn is over: the next utterance is accepted.
    await assert_turn_works(client, TURN_ID_2)


async def test_cancel_for_an_unknown_turn_is_ignored(client: WsClient) -> None:
    await client.send_json(cancel(TURN_ID_2))

    await client.expect_silence()
    await assert_turn_works(client)


async def test_cancel_after_the_turn_ended_is_ignored(client: WsClient) -> None:
    await assert_turn_works(client, TURN_ID)

    await client.send_json(cancel(TURN_ID))

    await client.expect_silence()


async def test_every_event_has_version_1(client: WsClient) -> None:
    await client.send_json(utterance("Salut"))

    for event in await client.receive_until("agent.turn.done"):
        assert event["v"] == 1
        assert event["turn_id"] == TURN_ID
