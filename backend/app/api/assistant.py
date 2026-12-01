"""`WS /ws/assistant`: the text assistant, protocol v1 (GH-26 B1, B3, B6–B8, N7–N10,
A17–A24; C-002, D-026, D-019, D-020, PATTERN-004, PATTERN-006, PATTERN-007).

Connect: the `Origin` header must equal `APP_ORIGIN`, else the handshake is refused
with close code 4403 (a dependency, before accept). After accept, a successful
`session.start {access_token}` must arrive within `SESSION_START_TIMEOUT_S`, else
the socket closes with 4401; a bad token or an unknown user closes it with 4401 at
once. The token is checked once: the session may outlive it. Any role.

A session: one `conversations` row (channel `text`, `ended_at` set on any close) and
one in-memory `AgentSession`; `session.start {resume: true}` reopens the last
conversation active within 24 h with its history and sends `conversation.history`;
`conversation.new` starts an empty one (D-026).
One turn at a time, run as a task so that
`turn.cancel` can stop it. A turn checks the caps once, stores the utterance, then
consumes `run_turn` (GH-21): a `tool` row per tool that ran, the `assistant` row
with the text sent, then the events (nothing before the guard passed, PATTERN-004).
The tools get the session's conversation, so its cart (GH-35); `ui.cart_updated` and
`proposal.created` carry the cart and the proposal as read when they are sent.
An answer to a proposal sends one `proposal.*` or `confirmation.required` event
(GH-36).
Every row is its own committed write, finished even when the turn is cancelled.
"""

import asyncio
import base64
import json
import logging
import os
import time
from collections.abc import AsyncGenerator, Coroutine, Mapping
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Annotated, Any, cast

import jwt
from fastapi import APIRouter, Depends, WebSocket, WebSocketException
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.websockets import WebSocketDisconnect

from app.agent.conversation import (
    Role,
    add_message,
    end_conversation,
    resume_conversation,
    start_conversation,
)
from app.agent.llm import AnthropicLlmProvider, LlmProvider
from app.agent.metered import check_utterance_caps
from app.agent.orchestrator import (
    AgentSession,
    CartUpdated,
    ProposalCreated,
    ProposalStatus,
    ShowImages,
    ShowProducts,
    Speech,
    ToolRan,
    TurnEnd,
    TurnEvent,
    run_turn,
)
from app.agent.texts import LIMIT_REACHED
from app.agent.tools import tool_context_for
from app.api.products import product_cards, product_images
from app.auth.tokens import decode_access_token
from app.indexing.embeddings import EmbeddingProvider, OpenAIEmbeddingProvider
from app.models import User
from app.orders.cart import CheckoutError, read_cart
from app.orders.proposals import proposal_view
from app.schemas.assistant import (
    CLIENT_MESSAGE,
    MAX_AUDIO_BYTES,
    MAX_FRAME_BYTES,
    MAX_UTTERANCE_CHARS,
    PROTOCOL_VERSION,
    AudioUtterance,
    ClientMessage,
    ConversationNew,
    ErrorCode,
    SessionStart,
    TextUtterance,
    TurnCancel,
    TurnStatus,
    audio_chunk,
    cart_updated,
    error_event,
    event,
    limit_reached,
    proposal_created,
    proposal_status,
    show_images,
    show_products,
    text_delta,
    transcript_final,
    turn_done,
)
from app.search import QueryEmbeddingCache
from app.usage.ledger import ConfigError
from app.voice.stt import OpenAISttProvider, SttProvider, metered_transcribe
from app.voice.tts import (
    TtsProvider,
    display_sentences,
    metered_synthesize,
    normalize,
    provider_from_env,
)

logger = logging.getLogger("app.assistant")

SESSION_START_TIMEOUT_S = 10.0  # from accept to a successful session.start (B3)
AUDIO_FRAME_TIMEOUT_S = 10.0  # from an audio.utterance header to its binary frame
CLOSE_UNAUTHORIZED = 4401
CLOSE_FORBIDDEN_ORIGIN = 4403

# --- order events to a user's live sockets (GH-37 A8) ---------------------------------

# user id → that user's open sessions in this process. One api instance only: more
# instances would need Postgres LISTEN/NOTIFY (Q-011).
_LIVE: dict[int, set["_Connection"]] = {}


async def notify_user(user_id: int, event: dict[str, Any]) -> None:
    """Send `event` to every open session of `user_id` (no turn id); never raises."""
    for connection in list(_LIVE.get(user_id, ())):
        await connection._send(event)


def order_placed(order_id: int, status: str, total_minor: int) -> dict[str, Any]:
    return {
        "type": "order.placed",
        "v": PROTOCOL_VERSION,
        "order_id": order_id,
        "status": status,
        "total_minor": total_minor,
    }


def order_cancelled(order_id: int, status: str, total_minor: int) -> dict[str, Any]:
    """GH-38: the refund succeeded and the order is cancelled."""
    return {
        "type": "order.cancelled",
        "v": PROTOCOL_VERSION,
        "order_id": order_id,
        "status": status,
        "total_minor": total_minor,
    }


def order_payment_failed(order_id: int) -> dict[str, Any]:
    return {"type": "order.payment_failed", "v": PROTOCOL_VERSION, "order_id": order_id}


# --- the runtime (A24) ----------------------------------------------------------------


@dataclass(frozen=True)
class AssistantRuntime:
    """What every socket shares; built once in the lifespan, replaced in tests."""

    sessionmaker: async_sessionmaker[AsyncSession]
    llm: LlmProvider | None  # None while the key or the model is unset
    embeddings: EmbeddingProvider | None  # likewise
    env: Mapping[str, str]
    stt: SttProvider | None = None  # GH-51: None while the key or STT_MODEL is unset
    tts: TtsProvider | None = None  # GH-52: None while the Azure key or region is unset


def runtime_from_env(
    env: Mapping[str, str], sessionmaker: async_sessionmaker[AsyncSession]
) -> AssistantRuntime:
    """The real providers, each only when its key and model are set (PATTERN-019)."""
    llm: LlmProvider | None = None
    anthropic_key = env.get("ANTHROPIC_API_KEY", "").strip()
    llm_model = env.get("LLM_MODEL", "").strip()
    if anthropic_key and llm_model:
        llm = AnthropicLlmProvider(api_key=anthropic_key, model=llm_model)
    embeddings: EmbeddingProvider | None = None
    openai_key = env.get("OPENAI_API_KEY", "").strip()
    embedding_model = env.get("EMBEDDING_MODEL", "").strip()
    if openai_key and embedding_model:
        embeddings = OpenAIEmbeddingProvider(api_key=openai_key, model=embedding_model)
    stt: SttProvider | None = None
    stt_model = env.get("STT_MODEL", "").strip()
    if openai_key and stt_model:
        stt = OpenAISttProvider(api_key=openai_key, model=stt_model)
    return AssistantRuntime(
        sessionmaker=sessionmaker,
        llm=llm,
        embeddings=embeddings,
        env=env,
        stt=stt,
        tts=provider_from_env(env),
    )


def get_assistant_runtime(websocket: WebSocket) -> AssistantRuntime:
    runtime: AssistantRuntime = websocket.app.state.assistant
    return runtime


def require_app_origin(websocket: WebSocket) -> None:
    """Before accept: a browser page of another origin never gets a socket (B3)."""
    expected = os.environ.get("APP_ORIGIN")
    if not expected or websocket.headers.get("origin") != expected:
        raise WebSocketException(code=CLOSE_FORBIDDEN_ORIGIN)


Runtime = Annotated[AssistantRuntime, Depends(get_assistant_runtime)]

router = APIRouter(tags=["assistant"])


@router.websocket("/ws/assistant", dependencies=[Depends(require_app_origin)])
async def assistant_socket(websocket: WebSocket, runtime: Runtime) -> None:
    await websocket.accept()
    await _Connection(websocket, runtime).serve()


# --- frames (A18) ---------------------------------------------------------------------


def parse_frame(frame: Mapping[str, Any]) -> ClientMessage | ErrorCode:
    """The message, or the error code to answer with; never the input itself."""
    text = frame.get("text")
    if not isinstance(text, str) or len(text.encode("utf-8", "replace")) > (
        MAX_FRAME_BYTES
    ):
        return "invalid_message"
    try:
        data = json.loads(text)
        # A lone surrogate escape ("\ud800") cannot be stored as UTF-8.
        json.dumps(data, ensure_ascii=False).encode()
    except (ValueError, UnicodeEncodeError):
        return "invalid_message"
    if not isinstance(data, dict):
        return "invalid_message"
    version = data.get("v")
    if type(version) is not int or version != PROTOCOL_VERSION:
        return "unsupported_version"
    try:
        return CLIENT_MESSAGE.validate_python(data)
    except ValidationError:
        return "invalid_message"


async def _finished[T](write: Coroutine[Any, Any, T]) -> T:
    """Run a write to its end even when the caller is cancelled (once), then let the
    cancel go on (A22)."""
    task = asyncio.ensure_future(write)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait([task])
        raise


# --- one connection -------------------------------------------------------------------


@dataclass
class _Turn:
    turn_id: str
    task: asyncio.Task[None] | None = None
    ended: bool = False  # its agent.turn.done was sent (or is being sent)
    speak: bool = False  # GH-52: the client asked for audio
    started: float = field(default_factory=time.perf_counter)
    first_audio: bool = False


@dataclass(eq=False)  # hashed by identity: kept in _LIVE (GH-37)
class _Connection:
    websocket: WebSocket
    runtime: AssistantRuntime
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    closed: bool = False
    user_id: int | None = None
    conversation_id: int | None = None
    agent: AgentSession | None = None
    turn: _Turn | None = None

    async def serve(self) -> None:
        try:
            if not await self._await_session():
                return
            while True:
                message = await self._next_message()
                if message is None:
                    return
                if isinstance(message, SessionStart):
                    await self._send(error_event("session_already_started"))
                elif isinstance(message, TextUtterance):
                    await self._start_turn(message)
                elif isinstance(message, AudioUtterance):
                    audio = await self._next_audio(message)
                    if self.closed:
                        return
                    if audio is not None:
                        await self._start_turn(message, audio)
                elif isinstance(message, TurnCancel):
                    await self._cancel_turn(message.turn_id)
                elif isinstance(message, ConversationNew):
                    await self._new_conversation()
        finally:
            await self._shutdown()

    # --- frames in and out ------------------------------------------------------------

    async def _next_message(self) -> ClientMessage | None:
        """The next valid message; None once the client is gone. Invalid frames are
        answered here and the socket stays open."""
        while True:
            frame = await self.websocket.receive()
            if frame["type"] == "websocket.disconnect":
                self.closed = True
                return None
            parsed = parse_frame(frame)
            if isinstance(parsed, str):
                await self._send(error_event(parsed))
                continue
            return parsed

    async def _next_audio(self, header: AudioUtterance) -> bytes | None:
        """The binary frame after an audio.utterance header (GH-51, C-002); None
        (after `invalid_message`) for anything else. Never logged (D-020)."""
        try:
            async with asyncio.timeout(AUDIO_FRAME_TIMEOUT_S):
                frame = await self.websocket.receive()
        except TimeoutError:
            frame = {}
        if frame.get("type") == "websocket.disconnect":
            self.closed = True
            return None
        audio = frame.get("bytes")
        if isinstance(audio, bytes) and 0 < len(audio) <= MAX_AUDIO_BYTES:
            return audio
        await self._send(error_event("invalid_message", header.turn_id))
        return None

    async def _send(self, event: dict[str, Any]) -> None:
        text = json.dumps(event, ensure_ascii=False)
        async with self.send_lock:
            if self.closed:
                return
            try:
                await self.websocket.send_text(text)
            except (WebSocketDisconnect, RuntimeError, OSError):
                self.closed = True

    async def _close(self, code: int) -> None:
        async with self.send_lock:
            if self.closed:
                return
            self.closed = True
            try:
                await self.websocket.close(code=code)
            except (WebSocketDisconnect, RuntimeError, OSError):
                pass

    # --- session.start (B3, N7) -------------------------------------------------------

    async def _await_session(self) -> bool:
        """True once a session started; False when the socket closed first."""
        deadline = asyncio.get_running_loop().time() + SESSION_START_TIMEOUT_S
        while True:
            try:
                async with asyncio.timeout_at(deadline):
                    message = await self._next_message()
            except TimeoutError:
                await self._close(CLOSE_UNAUTHORIZED)
                return False
            if message is None:
                return False
            if not isinstance(message, SessionStart):
                await self._send(
                    error_event("no_session", getattr(message, "turn_id", None))
                )
                continue
            user_id = await self._authenticate(message.access_token)
            if user_id is None:
                await self._close(CLOSE_UNAUTHORIZED)
                return False
            await self._start_session(user_id, message.resume)
            return True

    async def _authenticate(self, token: str) -> int | None:
        """The user of a valid access token, any role; checked once per session."""
        try:
            user_id = decode_access_token(token)
        except jwt.InvalidTokenError:
            return None
        async with self.runtime.sessionmaker() as db:
            user = await db.get(User, user_id)
        return None if user is None else user.id

    async def _start_session(self, user_id: int, resume: bool = False) -> None:
        runtime = self.runtime
        self.user_id = user_id
        _LIVE.setdefault(user_id, set()).add(self)
        history: list[dict[str, Any]] = []
        resumed = (
            await _finished(resume_conversation(runtime.sessionmaker, user_id))
            if resume
            else None
        )
        if resumed is None:
            self.conversation_id = await _finished(
                start_conversation(runtime.sessionmaker, user_id)
            )
        else:
            self.conversation_id, history = resumed
        if resume:  # D-026: the texts to show again; none for a new one
            await self._send(
                event(
                    "conversation.history",
                    messages=[
                        {"role": m["role"], "text": m["content"]} for m in history
                    ],
                )
            )
        await self._make_agent(history)

    async def _new_conversation(self) -> None:
        """D-026: stop the running turn, end this conversation, start an empty one
        (and so an empty cart, GH-35)."""
        assert self.user_id is not None and self.conversation_id is not None
        turn = self.turn
        if turn is not None and turn.task is not None and not turn.task.done():
            await self._cancel_turn(turn.turn_id)
        sm = self.runtime.sessionmaker
        await _finished(end_conversation(sm, self.conversation_id))
        self.conversation_id = await _finished(start_conversation(sm, self.user_id))
        self.agent = None
        await self._send(event("conversation.history", messages=[]))
        await self._make_agent([])

    async def _make_agent(self, history: list[dict[str, Any]]) -> None:
        runtime = self.runtime
        user_id = self.user_id
        assert user_id is not None
        if runtime.llm is None or runtime.embeddings is None:
            return  # every utterance gets assistant_unavailable (A24)
        try:
            tools = await tool_context_for(
                runtime.sessionmaker,
                user_id=user_id,
                embedding_provider=runtime.embeddings,
                cache=QueryEmbeddingCache(),
                env=runtime.env,
                conversation_id=self.conversation_id,
            )
        except LookupError:
            logger.error("assistant unavailable: no store exists")
            return
        self.agent = AgentSession(
            user_id=user_id,
            conversation_id=self.conversation_id,
            tools=tools,
            history=history,
        )

    async def _shutdown(self) -> None:
        """On any close: stop the running turn (once), then close the conversation."""
        if self.user_id is not None:
            live = _LIVE.get(self.user_id)
            if live is not None:
                live.discard(self)
                if not live:
                    _LIVE.pop(self.user_id, None)
        turn = self.turn
        if turn is not None and turn.task is not None and not turn.task.done():
            turn.task.cancel()
            await asyncio.wait([turn.task])
        if self.conversation_id is not None:
            await _finished(
                end_conversation(self.runtime.sessionmaker, self.conversation_id)
            )

    # --- turns (N8, N10) --------------------------------------------------------------

    async def _start_turn(
        self, message: TextUtterance | AudioUtterance, audio: bytes | None = None
    ) -> None:
        if self.turn is not None and not self.turn.ended:
            await self._send(error_event("turn_in_progress", message.turn_id))
            return
        turn = _Turn(message.turn_id, speak=message.speak)
        turn.task = asyncio.create_task(self._run_turn(turn, message, audio))
        self.turn = turn

    async def _cancel_turn(self, turn_id: str) -> None:
        """Cancel the running turn once; an unknown or ended turn is ignored."""
        turn = self.turn
        if turn is None or turn.ended or turn.turn_id != turn_id or turn.task is None:
            return
        turn.task.cancel()
        await asyncio.wait([turn.task])
        await self._end(turn, "cancelled")

    async def _end(self, turn: _Turn, status: TurnStatus) -> None:
        if turn.ended:
            return
        turn.ended = True
        await self._send(turn_done(turn.turn_id, status))

    async def _store(
        self,
        role: Role,
        content: str,
        tool_name: str | None = None,
        transcript_audio_ms: int | None = None,
    ) -> None:
        assert self.conversation_id is not None
        await _finished(
            add_message(
                self.runtime.sessionmaker,
                self.conversation_id,
                role,
                content,
                tool_name,
                transcript_audio_ms,
            )
        )

    async def _limit(self, turn: _Turn, text: str) -> None:
        await self._store("assistant", text)
        await self._send(limit_reached(turn.turn_id, text))
        await self._end(turn, "limit")

    async def _unavailable(self, turn: _Turn) -> None:
        await self._send(error_event("assistant_unavailable", turn.turn_id))
        await self._end(turn, "error")

    async def _run_turn(
        self,
        turn: _Turn,
        message: TextUtterance | AudioUtterance,
        audio: bytes | None,
    ) -> None:
        try:
            if isinstance(message, AudioUtterance):
                assert audio is not None
                await self._play_voice_turn(turn, message, audio)
            else:
                await self._play_turn(turn, message.text)
        except Exception:
            logger.exception(
                "assistant turn failed conversation_id=%s turn_id=%s",
                self.conversation_id,
                turn.turn_id,
            )
            if not turn.ended:
                await self._unavailable(turn)

    async def _play_turn(self, turn: _Turn, text: str) -> None:
        runtime = self.runtime
        assert self.user_id is not None
        configured = True
        try:
            limit = await check_utterance_caps(
                runtime.sessionmaker, user_id=self.user_id, env=runtime.env
            )
        except ConfigError as exc:
            logger.error("assistant unavailable: %s", exc)
            limit, configured = None, False
        # Stored always, also at a cap: it counts toward the per-user cap (D-019).
        await self._store("user", text)
        if limit is not None:
            await self._limit(turn, limit.text)
            return
        if not configured or self.agent is None or runtime.llm is None:
            await self._unavailable(turn)
            return
        await self._run_agent(turn, text)

    async def _play_voice_turn(
        self, turn: _Turn, header: AudioUtterance, audio: bytes
    ) -> None:
        """Caps → STT → transcript.final → the text turn (GH-51). At a cap no user
        row is stored (there is no transcript); the audio is never stored."""
        runtime = self.runtime
        assert self.user_id is not None
        try:
            limit = await check_utterance_caps(
                runtime.sessionmaker, user_id=self.user_id, env=runtime.env
            )
        except ConfigError as exc:
            logger.error("assistant unavailable: %s", exc)
            await self._unavailable(turn)
            return
        if limit is not None:
            await self._limit(turn, limit.text)
            return
        if runtime.stt is None or self.agent is None or runtime.llm is None:
            await self._unavailable(turn)
            return
        started = time.perf_counter()
        try:
            result = await metered_transcribe(
                runtime.sessionmaker,
                provider=runtime.stt,
                user_id=self.user_id,
                audio=audio,
                mime_type=header.mime_type,
                duration_ms=header.duration_ms,
                env=runtime.env,
            )
        except ConfigError as exc:
            logger.error("assistant unavailable: %s", exc)
            await self._unavailable(turn)
            return
        logger.info(
            "latency stage=stt ms=%d turn_id=%s",
            round((time.perf_counter() - started) * 1000),
            turn.turn_id,
        )
        if not isinstance(result, str):
            await self._limit(turn, result.text)
            return
        text = result.strip()[:MAX_UTTERANCE_CHARS]
        if not text:
            await self._send(error_event("empty_transcript", turn.turn_id))
            await self._end(turn, "error")
            return
        await self._send(transcript_final(turn.turn_id, text))
        await self._store("user", text, transcript_audio_ms=header.duration_ms)
        await self._run_agent(turn, text)

    async def _run_agent(self, turn: _Turn, text: str) -> None:
        llm = self.runtime.llm
        assert self.agent is not None and llm is not None
        stream = cast(
            AsyncGenerator[TurnEvent, None],
            run_turn(self.agent, text, turn_id=turn.turn_id, llm=llm),
        )
        async with aclosing(stream) as events:
            async for item in events:
                await self._handle(turn, item)

    async def _speak(self, turn: _Turn, text: str) -> None:
        """GH-52: guarded text only, sentence by sentence, in order. Any failure
        leaves the reply text-only; a cancel stops it (it runs in the turn task)."""
        tts = self.runtime.tts
        if not turn.speak or tts is None:
            return
        assert self.user_id is not None
        try:
            for seq, (shown, sentence) in enumerate(display_sentences(text)):
                audio = await metered_synthesize(
                    self.runtime.sessionmaker,
                    provider=tts,
                    user_id=self.user_id,
                    text=normalize(sentence),
                    env=self.runtime.env,
                )
                if audio is None:
                    return
                if not turn.first_audio:
                    turn.first_audio = True
                    logger.info(
                        "latency stage=first_audio ms=%d turn_id=%s",
                        round((time.perf_counter() - turn.started) * 1000),
                        turn.turn_id,
                    )
                encoded = base64.b64encode(audio).decode()
                await self._send(
                    audio_chunk(turn.turn_id, seq, tts.mime_type, encoded, shown)
                )
        except Exception as exc:
            logger.error("tts failed turn_id=%s: %s", turn.turn_id, type(exc).__name__)

    async def _handle(self, turn: _Turn, item: TurnEvent) -> None:
        assert self.agent is not None
        store_id = self.agent.tools.store_id
        if isinstance(item, ToolRan):
            content = {"input": item.input, "result": json.loads(item.result)}
            await self._store(
                "tool", json.dumps(content, ensure_ascii=False), tool_name=item.name
            )
        elif isinstance(item, Speech):
            await self._store("assistant", item.text)
            await self._send(text_delta(turn.turn_id, item.text))
            await self._speak(turn, item.text)
        elif isinstance(item, ShowProducts):
            # Card data read now, not from the tool result (D-010, B6).
            async with self.runtime.sessionmaker() as db:
                cards = await product_cards(db, store_id, item.product_ids)
            if cards:
                products = [card.model_dump(mode="json") for card in cards]
                await self._send(show_products(turn.turn_id, products))
        elif isinstance(item, ShowImages):
            async with self.runtime.sessionmaker() as db:
                found = await product_images(db, store_id, item.product_id)
            if found is not None:
                images = [image.model_dump(mode="json") for image in found.images]
                await self._send(show_images(turn.turn_id, item.product_id, images))
        elif isinstance(item, CartUpdated):
            # Read now, like the cards (C-002, GH-35).
            try:
                async with self.runtime.sessionmaker() as db:
                    cart = await read_cart(
                        db,
                        user_id=self.agent.user_id,
                        conversation_id=self.conversation_id,
                    )
            except CheckoutError:
                return
            await self._send(cart_updated(turn.turn_id, cart))
        elif isinstance(item, ProposalCreated):
            async with self.runtime.sessionmaker() as db:
                proposal = await proposal_view(db, item.proposal_id, self.agent.user_id)
            if proposal is not None:
                await self._send(proposal_created(turn.turn_id, proposal))
        elif isinstance(item, ProposalStatus):
            await self._send(
                proposal_status(turn.turn_id, item.proposal_id, item.event, item.detail)
            )
        elif isinstance(item, TurnEnd):
            if item.status == "limit":
                await self._limit(turn, item.text or LIMIT_REACHED)
            elif item.status == "error":
                await self._unavailable(turn)
            else:
                await self._end(turn, "completed")
