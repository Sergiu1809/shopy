"""Assistant socket protocol v1 (GH-26 N8, A18, A20; C-002, PATTERN-006).

Client messages are strict models with `extra="forbid"`, one union on `type`. The
frame size and `v` are checked before the model (`app.api.assistant`). Server events
are plain dicts built here, every one with `v: 1`; error messages are fixed English
texts that never quote the input (D-021, C-001).
"""

from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictStr,
    StringConstraints,
    TypeAdapter,
)

PROTOCOL_VERSION = 1
MAX_FRAME_BYTES = 4096
MAX_UTTERANCE_CHARS = 500
# GH-51 (A1): one utterance's audio, sent as one binary frame after its header.
MAX_AUDIO_BYTES = 1024 * 1024
MAX_AUDIO_MS = 30_000

# A client-generated UUID, sent back exactly as written.
TurnId = Annotated[
    StrictStr,
    StringConstraints(
        pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{12}$"
    ),
]
UtteranceText = Annotated[
    StrictStr,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=MAX_UTTERANCE_CHARS
    ),
]
AccessToken = Annotated[StrictStr, StringConstraints(min_length=1, max_length=2048)]
Version = Literal[1]


class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SessionStart(_Message):
    type: Literal["session.start"]
    v: Version
    access_token: AccessToken
    resume: bool = False  # D-026: continue the last conversation, if recent


class ConversationNew(_Message):
    """D-026: end this conversation and start an empty one (the New chat button)."""

    type: Literal["conversation.new"]
    v: Version


class TextUtterance(_Message):
    type: Literal["text.utterance"]
    v: Version
    turn_id: TurnId
    text: UtteranceText
    speak: bool = False  # GH-52: also send the reply as agent.audio.chunk


class AudioUtterance(_Message):
    """The header; exactly one binary frame (the audio) follows (GH-51, C-002)."""

    type: Literal["audio.utterance"]
    v: Version
    turn_id: TurnId
    mime_type: Literal["audio/mp4", "audio/webm"]
    duration_ms: Annotated[int, Field(ge=1, le=MAX_AUDIO_MS)]
    speak: bool = False  # GH-52


class TurnCancel(_Message):
    type: Literal["turn.cancel"]
    v: Version
    turn_id: TurnId


ClientMessage = (
    SessionStart | TextUtterance | AudioUtterance | TurnCancel | ConversationNew
)
CLIENT_MESSAGE: TypeAdapter[ClientMessage] = TypeAdapter(
    Annotated[ClientMessage, Field(discriminator="type")]
)


# --- server events --------------------------------------------------------------------

TurnStatus = Literal["completed", "cancelled", "limit", "error"]
ErrorCode = Literal[
    "invalid_message",
    "unsupported_version",
    "no_session",
    "session_already_started",
    "turn_in_progress",
    "assistant_unavailable",
    "empty_transcript",
]

ERROR_MESSAGES: dict[ErrorCode, str] = {
    "invalid_message": "Invalid message.",
    "unsupported_version": "Unsupported protocol version; send v 1.",
    "no_session": "Send session.start first.",
    "session_already_started": "The session has already started.",
    "turn_in_progress": "A turn is already in progress.",
    "assistant_unavailable": "The assistant is unavailable right now.",
    "empty_transcript": "Nothing was heard; please try again.",
}


def event(event_type: str, turn_id: str | None = None, **fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"type": event_type, "v": PROTOCOL_VERSION}
    if turn_id is not None:
        body["turn_id"] = turn_id
    return {**body, **fields}


def error_event(code: ErrorCode, turn_id: str | None = None) -> dict[str, Any]:
    return event("error", turn_id, code=code, message=ERROR_MESSAGES[code])


def text_delta(turn_id: str, text: str) -> dict[str, Any]:
    return event("agent.text.delta", turn_id, text=text)


def audio_chunk(
    turn_id: str, seq: int, mime_type: str, audio: str, text: str
) -> dict[str, Any]:
    """GH-52: one spoken sentence, base64, in `seq` order; `text` is the sentence as
    shown on screen (before normalization), so the client can reveal it as it plays."""
    return event(
        "agent.audio.chunk",
        turn_id,
        seq=seq,
        mime_type=mime_type,
        audio=audio,
        text=text,
    )


def transcript_final(turn_id: str, text: str) -> dict[str, Any]:
    return event("transcript.final", turn_id, text=text)


def turn_done(turn_id: str, status: TurnStatus) -> dict[str, Any]:
    return event("agent.turn.done", turn_id, status=status)


def limit_reached(turn_id: str, text: str) -> dict[str, Any]:
    return event("limit.reached", turn_id, text=text)


def show_products(turn_id: str, products: list[dict[str, Any]]) -> dict[str, Any]:
    return event("ui.show_products", turn_id, products=products)


def show_images(
    turn_id: str, product_id: int, images: list[dict[str, Any]]
) -> dict[str, Any]:
    return event("ui.show_images", turn_id, product_id=product_id, images=images)


def cart_updated(turn_id: str, cart: dict[str, Any]) -> dict[str, Any]:
    return event("ui.cart_updated", turn_id, cart=cart)


def proposal_created(turn_id: str, proposal: dict[str, Any]) -> dict[str, Any]:
    return event("proposal.created", turn_id, proposal=proposal)


# GH-36: the answer to a proposal (C-002). Orchestrator event → socket event type.
PROPOSAL_EVENTS = {
    "ambiguous": "proposal.ambiguous",
    "screen_fallback": "proposal.screen_fallback",
    "invalidated": "proposal.invalidated",
    "expired": "proposal.expired",
    "confirmation_required": "confirmation.required",
}
# The detail fields each event carries.
_PROPOSAL_EVENT_FIELDS = {
    "ambiguous": ("ambiguous_count",),
    "invalidated": ("changes",),
    "confirmation_required": ("expires_at",),
}


def proposal_status(
    turn_id: str, proposal_id: int, kind: str, detail: dict[str, Any]
) -> dict[str, Any]:
    fields = {name: detail[name] for name in _PROPOSAL_EVENT_FIELDS.get(kind, ())}
    return event(PROPOSAL_EVENTS[kind], turn_id, proposal_id=proposal_id, **fields)
