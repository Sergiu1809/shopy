"""A small ASGI WebSocket driver for the assistant socket tests (GH-26 A23).

The app's ASGI callable runs as a task on the test's own event loop, so the handler
and asyncpg share one loop (the reason of PATTERN-015; Starlette's `TestClient` runs
the app on another loop). Two queues stand for the network: `inbound` holds what
the client sends (`websocket.connect`, `websocket.receive`, `websocket.disconnect`),
`outbound` what the app sends (`websocket.accept`, `websocket.send`,
`websocket.close`). No new dependency.

Also the shared setup of the socket tests: the runtime override, users, tokens and
the session handshake.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator, Mapping, MutableMapping
from contextlib import contextmanager
from typing import Any

import jwt
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.llm import LlmProvider
from app.api.assistant import AssistantRuntime, get_assistant_runtime
from app.auth.tokens import create_access_token
from app.indexing.embeddings import EmbeddingProvider
from tests.conftest import APP_ORIGIN
from tests.llm_data import LLM_ENV, scalar_insert

Sessionmaker = async_sessionmaker[AsyncSession]

PATH = "/ws/assistant"
TIMEOUT = 5.0  # seconds a test waits for one server message
QUIET = 0.2  # seconds of silence that count as "nothing was sent"
TURN_ID = "0b6a3c1e-2f4d-4a5b-8c7d-9e0f1a2b3c4d"
TURN_ID_2 = "1c7b4d2f-3a5e-4b6c-9d8e-0f1a2b3c4d5e"


class WsClosed(Exception):
    """The server closed the socket (or refused the handshake) with `code`."""

    def __init__(self, code: int) -> None:
        super().__init__(f"closed with {code}")
        self.code = code


class WsClient:
    """One client connection to the app, driven message by message."""

    def __init__(self, app: FastAPI, scope: dict[str, Any]) -> None:
        self.app = app
        self.scope = scope
        self.inbound: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.outbound: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.accepted = False
        self.close_code: int | None = None
        self.task: asyncio.Task[None] = asyncio.create_task(self._run())

    async def _run(self) -> None:
        await self.app(self.scope, self.inbound.get, self._from_app)

    async def _from_app(self, message: MutableMapping[str, Any]) -> None:
        await self.outbound.put(dict(message))

    async def _next(self, timeout: float) -> dict[str, Any]:
        """The app's next message; the app's own exception if it crashed."""
        get = asyncio.ensure_future(self.outbound.get())
        done, _ = await asyncio.wait(
            {get, self.task}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
        )
        if get in done:
            return get.result()
        get.cancel()
        if self.task in done:
            self.task.result()  # raises the app's exception, if any
            raise AssertionError("the app ended without closing the socket")
        raise TimeoutError(f"no message from the server within {timeout} s")

    async def handshake(self, timeout: float = TIMEOUT) -> None:
        await self.inbound.put({"type": "websocket.connect"})
        message = await self._next(timeout)
        if message["type"] == "websocket.accept":
            self.accepted = True
        elif message["type"] == "websocket.close":
            self.close_code = int(message.get("code", 1000))
        elif message["type"] == "websocket.http.response.start":
            self.close_code = int(message["status"])  # a plain HTTP denial
        else:
            raise AssertionError(f"unexpected handshake answer {message['type']}")

    # --- client → server --------------------------------------------------------------

    async def send_text(self, text: str) -> None:
        await self.inbound.put({"type": "websocket.receive", "text": text})

    async def send_json(self, data: Any) -> None:
        await self.send_text(json.dumps(data, ensure_ascii=False))

    async def send_bytes(self, data: bytes) -> None:
        await self.inbound.put({"type": "websocket.receive", "bytes": data})

    async def close(self, code: int = 1000, timeout: float = TIMEOUT) -> None:
        """The client goes away; waits until the app's handler has returned."""
        await self.inbound.put({"type": "websocket.disconnect", "code": code})
        await asyncio.wait_for(self.task, timeout)

    # --- server → client --------------------------------------------------------------

    async def receive_json(self, timeout: float = TIMEOUT) -> Any:
        message = await self._next(timeout)
        if message["type"] == "websocket.close":
            self.close_code = int(message.get("code", 1000))
            raise WsClosed(self.close_code)
        assert message["type"] == "websocket.send", message
        assert message.get("text") is not None, "the server sent a binary frame"
        return json.loads(message["text"])

    async def receive_until(
        self, event_type: str, timeout: float = TIMEOUT
    ) -> list[dict[str, Any]]:
        """Every event up to and including the first of `event_type`."""
        events: list[dict[str, Any]] = []
        while True:
            event = await self.receive_json(timeout)
            events.append(event)
            if event["type"] == event_type:
                return events

    async def expect_close(self, timeout: float = TIMEOUT) -> int:
        """The close code; fails if a data message comes first."""
        message = await self._next(timeout)
        assert message["type"] == "websocket.close", message
        self.close_code = int(message.get("code", 1000))
        return self.close_code

    async def expect_silence(self, timeout: float = QUIET) -> None:
        try:
            message = await self._next(timeout)
        except TimeoutError:
            return
        raise AssertionError(f"unexpected server message {message}")

    async def stop(self) -> None:
        """Test teardown: disconnect if still open, never leave the task running."""
        if not self.task.done():
            await self.inbound.put({"type": "websocket.disconnect", "code": 1000})
            try:
                await asyncio.wait_for(self.task, TIMEOUT)
            except TimeoutError:
                self.task.cancel()


async def connect(
    app: FastAPI,
    *,
    origin: str | None = APP_ORIGIN,
    path: str = PATH,
    headers: Mapping[str, str] | None = None,
) -> WsClient:
    """Open a socket to `path` and play the handshake (accepted or refused)."""
    raw_headers = [(b"host", b"test")]
    if origin is not None:
        raw_headers.append((b"origin", origin.encode()))
    for name, value in (headers or {}).items():
        raw_headers.append((name.lower().encode(), value.encode()))
    scope: dict[str, Any] = {
        "type": "websocket",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "scheme": "wss",
        "server": ("test", 443),
        "client": ("203.0.113.1", 50000),
        "root_path": "",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": raw_headers,
        "subprotocols": [],
        "state": {},
        "extensions": {"websocket.http.response": {}},
    }
    client = WsClient(app, scope)
    await client.handshake()
    return client


# --- shared setup of the socket tests -------------------------------------------------


def make_runtime(
    sm: Sessionmaker,
    llm: LlmProvider | None,
    embeddings: EmbeddingProvider | None,
    env: Mapping[str, str] = LLM_ENV,
    stt: Any = None,
    tts: Any = None,
) -> AssistantRuntime:
    return AssistantRuntime(
        sessionmaker=sm, llm=llm, embeddings=embeddings, env=env, stt=stt, tts=tts
    )


@contextmanager
def runtime_override(app: FastAPI, runtime: AssistantRuntime) -> Iterator[None]:
    app.dependency_overrides[get_assistant_runtime] = lambda: runtime
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_assistant_runtime, None)


async def make_admin(sm: Sessionmaker, email: str = "admin@example.ro") -> int:
    return await scalar_insert(
        sm,
        "INSERT INTO users (email, password_hash, role) VALUES (:email, 'hash',"
        " 'admin') RETURNING id",
        email=email,
    )


def token_for(user_id: int) -> str:
    return create_access_token(user_id)


def crafted_token(secret: str | None = None, **claims: Any) -> str:
    """An HS256 access token with chosen claims; a claim set to None is left out."""
    import os

    now = int(time.time())
    payload = {"iat": now, "exp": now + 900, "type": "access", **claims}
    payload = {k: v for k, v in payload.items() if v is not None}
    return jwt.encode(payload, secret or os.environ["JWT_SECRET"], algorithm="HS256")


def start(token: str) -> dict[str, Any]:
    return {"type": "session.start", "v": 1, "access_token": token}


def utterance(text: str, turn_id: str = TURN_ID) -> dict[str, Any]:
    return {"type": "text.utterance", "v": 1, "turn_id": turn_id, "text": text}


def audio_utterance(
    turn_id: str = TURN_ID,
    mime_type: str = "audio/mp4",
    duration_ms: int = 2500,
    **extra: Any,
) -> dict[str, Any]:
    """GH-51: the header; the audio follows as one binary frame."""
    return {
        "type": "audio.utterance",
        "v": 1,
        "turn_id": turn_id,
        "mime_type": mime_type,
        "duration_ms": duration_ms,
        **extra,
    }


def cancel(turn_id: str = TURN_ID) -> dict[str, Any]:
    return {"type": "turn.cancel", "v": 1, "turn_id": turn_id}


async def eventually(check: Any, timeout: float = TIMEOUT) -> Any:
    """Poll an async `check()` until it returns a truthy value (the server sends no
    acknowledgement of `session.start`, so a test waits for its row)."""
    deadline = time.monotonic() + timeout
    while True:
        value = await check()
        if value:
            return value
        if time.monotonic() > deadline:
            raise TimeoutError("the condition never held")
        await asyncio.sleep(0.02)


async def open_session(app: FastAPI, user_id: int) -> WsClient:
    """A connected socket with a started session (no acknowledgement is sent: the
    first successful turn shows it)."""
    client = await connect(app)
    assert client.accepted
    await client.send_json(start(token_for(user_id)))
    return client
