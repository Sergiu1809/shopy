"""Voice turns over the assistant socket (GH-51; C-002, D-019, D-020, PATTERN-023).

`audio.utterance` header + one binary frame → caps → STT → `transcript.final` → the
text turn. STT, LLM and embeddings are stubs (PATTERN-012).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.assistant import get_assistant_runtime
from app.voice.stt import PRICE_VARIABLE, SttError
from tests.agent_data import final
from tests.indexing_data import add_ledger, ledger_rows, rows
from tests.llm_data import LLM_ENV, add_messages, make_conversation
from tests.stubs import StubEmbeddingProvider, StubLlmProvider, StubSttProvider
from tests.tool_data import Catalog, make_catalog, make_customer
from tests.ws import (
    TURN_ID,
    WsClient,
    audio_utterance,
    make_runtime,
    open_session,
)

Sessionmaker = async_sessionmaker[AsyncSession]
TRANSCRIPT = "Vreau un hanorac negru."
AUDIO = b"\x00\x00\x00\x18ftypmp42fake-audio"
VOICE_ENV = {**LLM_ENV, "STT_MODEL": "stt-test-model", PRICE_VARIABLE: "0.006"}


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def catalog(sm: Sessionmaker) -> Catalog:
    return await make_catalog(sm)


@pytest.fixture
async def customer(sm: Sessionmaker, catalog: Catalog) -> int:
    return await make_customer(sm)


@pytest.fixture
def base_app() -> FastAPI:
    from app.main import app

    return app


@pytest.fixture
async def clients() -> AsyncIterator[list[WsClient]]:
    opened: list[WsClient] = []
    yield opened
    for client in opened:
        await client.stop()


@pytest.fixture
def serve(
    base_app: FastAPI, sm: Sessionmaker, customer: int, clients: list[WsClient]
) -> Iterator[Any]:
    async def make(llm: Any, stt: Any, env: dict[str, str] | None = None) -> WsClient:
        runtime = make_runtime(
            sm, llm, StubEmbeddingProvider(), env or VOICE_ENV, stt=stt
        )
        base_app.dependency_overrides[get_assistant_runtime] = lambda: runtime
        client = await open_session(base_app, customer)
        clients.append(client)
        return client

    try:
        yield make
    finally:
        base_app.dependency_overrides.pop(get_assistant_runtime, None)


async def messages(sm: Sessionmaker) -> list[Any]:
    return await rows(
        sm, "SELECT role, content, transcript_audio_ms FROM messages ORDER BY id"
    )


async def speak(client: WsClient, audio: bytes = AUDIO, **header: Any) -> None:
    await client.send_json(audio_utterance(**header))
    await client.send_bytes(audio)


def error(code: str, message: str) -> dict[str, Any]:
    return {
        "type": "error",
        "v": 1,
        "turn_id": TURN_ID,
        "code": code,
        "message": message,
    }


DONE_ERROR = {"type": "agent.turn.done", "v": 1, "turn_id": TURN_ID, "status": "error"}
UNAVAILABLE = error("assistant_unavailable", "The assistant is unavailable right now.")


async def test_voice_turn(
    serve: Any, sm: Sessionmaker, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    stt = StubSttProvider(f"  {TRANSCRIPT}  ")
    client = await serve(StubLlmProvider(final("Salut!")), stt)

    await speak(client, duration_ms=2500)
    events = await client.receive_until("agent.turn.done")

    assert events == [
        {"type": "transcript.final", "v": 1, "turn_id": TURN_ID, "text": TRANSCRIPT},
        {"type": "agent.text.delta", "v": 1, "turn_id": TURN_ID, "text": "Salut!"},
        {"type": "agent.turn.done", "v": 1, "turn_id": TURN_ID, "status": "completed"},
    ]
    assert stt.calls == [(AUDIO, "audio/mp4")]
    stored = await messages(sm)
    assert [(m.role, m.content, m.transcript_audio_ms) for m in stored] == [
        ("user", TRANSCRIPT, 2500),
        ("assistant", "Salut!", None),
    ]
    assert "stt" in [r.operation for r in await ledger_rows(sm)]
    # No audio anywhere in the logs (D-020); latency per stage (brief §9.1).
    assert "fake-audio" not in caplog.text
    for stage in ("stt", "llm", "guard"):
        assert f"latency stage={stage} " in caplog.text


async def test_long_transcript_is_cut(serve: Any, sm: Sessionmaker) -> None:
    client = await serve(StubLlmProvider(final("Salut!")), StubSttProvider("a" * 600))

    await speak(client)
    events = await client.receive_until("agent.turn.done")

    assert events[0]["text"] == "a" * 500


async def test_user_cap(serve: Any, sm: Sessionmaker, customer: int) -> None:
    earlier = await make_conversation(sm, customer)
    await add_messages(sm, earlier, 100)
    stt = StubSttProvider()
    client = await serve(StubLlmProvider(final("Salut!")), stt)

    await speak(client)
    events = await client.receive_until("agent.turn.done")

    assert [e["type"] for e in events] == ["limit.reached", "agent.turn.done"]
    assert events[1]["status"] == "limit"
    assert stt.calls == []


async def test_global_cap(serve: Any, sm: Sessionmaker) -> None:
    await add_ledger(sm, "1.00")
    stt = StubSttProvider()
    client = await serve(StubLlmProvider(final("Salut!")), stt)

    await speak(client)
    events = await client.receive_until("agent.turn.done")

    assert [e["type"] for e in events] == ["limit.reached", "agent.turn.done"]
    assert stt.calls == []
    assert [m.role for m in await messages(sm)] == ["assistant"]


async def test_missing_price(serve: Any, sm: Sessionmaker) -> None:
    env = {k: v for k, v in VOICE_ENV.items() if k != PRICE_VARIABLE}
    stt = StubSttProvider()
    client = await serve(StubLlmProvider(final("Salut!")), stt, env)

    await speak(client)

    assert await client.receive_until("agent.turn.done") == [UNAVAILABLE, DONE_ERROR]
    assert stt.calls == []


async def test_no_stt_provider(serve: Any) -> None:
    client = await serve(StubLlmProvider(final("Salut!")), None)

    await speak(client)

    assert await client.receive_until("agent.turn.done") == [UNAVAILABLE, DONE_ERROR]


async def test_stt_error(serve: Any, sm: Sessionmaker) -> None:
    stt = StubSttProvider(fail_with=SttError("openai APIError (500)"))
    client = await serve(StubLlmProvider(final("Salut!")), stt)

    await speak(client)

    assert await client.receive_until("agent.turn.done") == [UNAVAILABLE, DONE_ERROR]
    assert await messages(sm) == []


async def test_empty_transcript(serve: Any, sm: Sessionmaker) -> None:
    client = await serve(StubLlmProvider(final("Salut!")), StubSttProvider("  "))

    await speak(client)

    assert await client.receive_until("agent.turn.done") == [
        error("empty_transcript", "Nothing was heard; please try again."),
        DONE_ERROR,
    ]
    assert await messages(sm) == []
    assert [r.operation for r in await ledger_rows(sm)] == ["stt"]


INVALID = error("invalid_message", "Invalid message.")


@pytest.mark.parametrize(
    ("header", "audio"),
    [
        ({}, b""),
        ({}, b"a" * (1024 * 1024 + 1)),
        ({"duration_ms": 0}, AUDIO),
        ({"duration_ms": 30001}, AUDIO),
        ({"mime_type": "audio/wav"}, AUDIO),
    ],
)
async def test_invalid_audio(serve: Any, header: dict[str, Any], audio: bytes) -> None:
    stt = StubSttProvider()
    client = await serve(StubLlmProvider(final("Salut!")), stt)

    await client.send_json(audio_utterance(**header))
    if "duration_ms" not in header and "mime_type" not in header:
        await client.send_bytes(audio)
    reply = await client.receive_json()

    assert reply["type"] == "error"
    assert reply["code"] == "invalid_message"
    assert stt.calls == []
    await client.expect_silence()


async def test_header_then_text(serve: Any) -> None:
    stt = StubSttProvider()
    client = await serve(StubLlmProvider(final("Salut!")), stt)

    await client.send_json(audio_utterance())
    await client.send_text("not audio")

    assert await client.receive_json() == INVALID
    assert stt.calls == []
