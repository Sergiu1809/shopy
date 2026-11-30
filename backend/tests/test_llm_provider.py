"""The LLM provider (GH-20 N3, A3, A4; D-007, PATTERN-012, PATTERN-019).

`AnthropicLlmProvider` is tested with an injected fake client: `messages.stream(...)`
returns an async context manager whose iteration yields real `anthropic` 2.x event
and message types, built from the official reference (streaming.md: `message_start`,
`text`, `message_delta`; `get_final_message()`), and the autouse guard in conftest
fails any test that builds the real `AsyncAnthropic`. No database, no network.

As the SDK does, the fake yields both the raw `content_block_delta` and the `text`
event for one text fragment, so a fragment must become exactly one `TextDelta`.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Sequence
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from anthropic.lib.streaming import TextEvent
from anthropic.types import (
    Message,
    RawContentBlockDeltaEvent,
    RawContentBlockStartEvent,
    RawContentBlockStopEvent,
    RawMessageDeltaEvent,
    RawMessageStartEvent,
    RawMessageStopEvent,
)

from app.agent import llm
from app.agent.llm import (
    ANTHROPIC_TIMEOUT_SECONDS,
    MAX_TOKENS,
    PRICE_INPUT_VARIABLE,
    PRICE_OUTPUT_VARIABLE,
    AnthropicLlmProvider,
    LlmError,
    LlmProvider,
    LlmResult,
    TextDelta,
    UsageReport,
)
from tests.stubs import LLM_MODEL, StubLlmProvider

SYSTEM = "Ești asistentul magazinului."
MESSAGES = [{"role": "user", "content": "Vreau un hanorac negru"}]
TOOLS = [
    {
        "name": "get_product",
        "description": "Read one product.",
        "input_schema": {
            "type": "object",
            "properties": {"product_id": {"type": "integer"}},
            "required": ["product_id"],
            "additionalProperties": False,
        },
    }
]
# What an SDK error message can carry: it must never reach an LlmError.
SDK_MESSAGE = "Invalid x-api-key: sk-ant-****-leak. See https://docs..."
URL = "https://api.anthropic.com/v1/messages"

THINKING = {"type": "thinking", "thinking": "", "signature": "EuYBCkQYAiJA-sig"}
TEXT = {"type": "text", "text": "Bună ziua"}
TOOL_USE = {
    "type": "tool_use",
    "id": "toolu_01",
    "name": "get_product",
    "input": {"product_id": 7},
}


# --- the fake SDK client --------------------------------------------------------------


def message(
    content: Sequence[dict[str, Any]],
    *,
    stop_reason: str | None = "end_turn",
    input_tokens: int = 120,
    output_tokens: int = 57,
    stop_details: dict[str, Any] | None = None,
) -> Message:
    return Message.model_validate(
        {
            "id": "msg_01",
            "type": "message",
            "role": "assistant",
            "model": LLM_MODEL,
            "content": list(content),
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "stop_details": stop_details,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
        }
    )


def message_start(input_tokens: int = 120, output_tokens: int = 1) -> Any:
    return RawMessageStartEvent(
        type="message_start",
        message=message(
            [], stop_reason=None, input_tokens=input_tokens, output_tokens=output_tokens
        ),
    )


def text_events(index: int, fragment: str, snapshot: str) -> list[Any]:
    """What the SDK yields for one text fragment: the raw delta, then `text`."""
    return [
        RawContentBlockDeltaEvent.model_validate(
            {
                "type": "content_block_delta",
                "index": index,
                "delta": {"type": "text_delta", "text": fragment},
            }
        ),
        TextEvent(type="text", text=fragment, snapshot=snapshot),
    ]


def block_start(index: int, block: dict[str, Any]) -> Any:
    return RawContentBlockStartEvent.model_validate(
        {"type": "content_block_start", "index": index, "content_block": block}
    )


def block_stop(index: int) -> Any:
    return RawContentBlockStopEvent(type="content_block_stop", index=index)


def message_delta(output_tokens: int, stop_reason: str = "end_turn") -> Any:
    return RawMessageDeltaEvent.model_validate(
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": output_tokens},
        }
    )


def message_stop() -> Any:
    return RawMessageStopEvent(type="message_stop")


class FakeStream:
    """`AsyncMessageStream`: iterate the events, then `get_final_message()`."""

    def __init__(
        self,
        events: Sequence[Any],
        final: Message | None,
        enter_error: BaseException | None,
    ) -> None:
        self.events = list(events)
        self.final = final
        self.enter_error = enter_error
        self.exited = False

    async def __aenter__(self) -> FakeStream:
        # The SDK sends the request on enter: HTTP errors surface here.
        if self.enter_error is not None:
            raise self.enter_error
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.exited = True

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[Any]:
        for event in self.events:
            if isinstance(event, BaseException):
                raise event
            yield event

    async def get_final_message(self) -> Message:
        assert self.final is not None, "no final message in this script"
        return self.final


class FakeMessages:
    def __init__(
        self,
        events: Sequence[Any],
        final: Message | None,
        enter_error: BaseException | None,
    ) -> None:
        self.events = events
        self.final = final
        self.enter_error = enter_error
        self.requests: list[dict[str, Any]] = []
        self.streams: list[FakeStream] = []

    def stream(self, **kwargs: Any) -> FakeStream:
        self.requests.append(kwargs)
        stream = FakeStream(self.events, self.final, self.enter_error)
        self.streams.append(stream)
        return stream


def fake_client(
    events: Sequence[Any] = (),
    final: Message | None = None,
    enter_error: BaseException | None = None,
) -> Any:
    return SimpleNamespace(messages=FakeMessages(events, final, enter_error))


def provider_with(client: Any) -> AnthropicLlmProvider:
    return AnthropicLlmProvider(
        api_key="test-key-not-real", model=LLM_MODEL, client=client
    )


async def collect(
    provider: Any,
    *,
    tools: Sequence[dict[str, Any]] = TOOLS,
    items: list[Any] | None = None,
) -> list[Any]:
    """Every stream item; `items` (when given) keeps them if the stream raises."""
    found = items if items is not None else []
    async for item in provider.stream(
        system=SYSTEM, messages=MESSAGES, tools=tools, max_tokens=MAX_TOKENS
    ):
        found.append(item)
    return found


def tool_use_script() -> tuple[list[Any], Message]:
    """Thinking (omitted text, signature), one text block, one tool call."""
    events = [
        message_start(120, 1),
        block_start(0, {"type": "thinking", "thinking": "", "signature": ""}),
        block_stop(0),
        block_start(1, {"type": "text", "text": ""}),
        *text_events(1, "Bună", "Bună"),
        *text_events(1, " ziua", "Bună ziua"),
        block_stop(1),
        block_start(2, {**TOOL_USE, "input": {}}),
        block_stop(2),
        message_delta(42, "tool_use"),
        message_stop(),
    ]
    final = message(
        [THINKING, TEXT, TOOL_USE],
        stop_reason="tool_use",
        input_tokens=120,
        output_tokens=57,
    )
    return events, final


def status_error(
    cls: type[anthropic.APIStatusError], status: int
) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", URL)
    response = httpx2.Response(status, request=request)
    return cls(SDK_MESSAGE, response=response, body=None)


# --- constants and shape (N3, A3) -----------------------------------------------------


def test_constants() -> None:
    assert MAX_TOKENS == 4096  # gate B, A3 (was 1024)
    assert ANTHROPIC_TIMEOUT_SECONDS == 60
    assert PRICE_INPUT_VARIABLE == "PRICE_ANTHROPIC_INPUT_EUR_PER_1M_TOKENS"
    assert PRICE_OUTPUT_VARIABLE == "PRICE_ANTHROPIC_OUTPUT_EUR_PER_1M_TOKENS"


def test_provider_names() -> None:
    provider = provider_with(fake_client())

    assert provider.provider == "anthropic"  # the usage_ledger value
    assert provider.model == LLM_MODEL


async def test_request_shape() -> None:
    events, final = tool_use_script()
    client = fake_client(events, final)

    await collect(provider_with(client), tools=TOOLS)

    # Exactly these keys: no thinking, output_config, temperature, top_p, top_k,
    # tool_choice, cache_control or stream flag (A3).
    assert client.messages.requests == [
        {
            "model": LLM_MODEL,
            "max_tokens": 4096,
            "system": SYSTEM,
            "messages": MESSAGES,
            "tools": TOOLS,
        }
    ]
    assert client.messages.streams[0].exited is True


async def test_tools_omitted_when_empty() -> None:
    client = fake_client(
        [message_start(), *text_events(0, "Da", "Da"), message_delta(3)],
        message([{"type": "text", "text": "Da"}], output_tokens=3),
    )

    await collect(provider_with(client), tools=[])

    [request] = client.messages.requests
    assert "tools" not in request
    assert set(request) == {"model", "max_tokens", "system", "messages"}


async def test_max_tokens_is_passed_through() -> None:
    client = fake_client([message_start()], message([], output_tokens=1))
    provider = provider_with(client)

    async for _ in provider.stream(
        system=SYSTEM, messages=MESSAGES, tools=TOOLS, max_tokens=99
    ):
        pass

    assert client.messages.requests[0]["max_tokens"] == 99


# --- stream items (A4) ----------------------------------------------------------------


async def test_stream_items() -> None:
    events, final = tool_use_script()

    items = await collect(provider_with(fake_client(events, final)))

    kinds = [type(item) for item in items]
    assert kinds == [UsageReport, TextDelta, TextDelta, UsageReport, LlmResult]
    first, hello, rest, last, result = items
    # Input from message_start; output as reported so far (cumulative).
    assert (first.input_tokens, first.output_tokens) == (120, 1)
    assert [hello.text, rest.text] == ["Bună", " ziua"]
    assert (last.input_tokens, last.output_tokens) == (120, 42)
    assert result.text == "Bună ziua"
    assert result.stop_reason == "tool_use"
    assert result.refusal_category is None
    # Tokens of the final message, not the last report.
    assert (result.input_tokens, result.output_tokens) == (120, 57)


async def test_tool_calls_are_read_from_the_final_message() -> None:
    events, final = tool_use_script()

    *_, result = await collect(provider_with(fake_client(events, final)))

    [call] = result.tool_calls
    assert call.id == "toolu_01"
    assert call.name == "get_product"
    assert call.input == {"product_id": 7}


async def test_thinking_blocks_kept_unchanged() -> None:
    """Haiku 5.5 needs thinking blocks sent back unmodified with tool results."""
    events, final = tool_use_script()

    *_, result = await collect(provider_with(fake_client(events, final)))

    assert result.content == [THINKING, TEXT, TOOL_USE]
    assert result.content == [block.to_dict() for block in final.content]


async def test_text_blocks_are_joined() -> None:
    final = message(
        [
            {"type": "text", "text": "Am găsit "},
            TOOL_USE,
            {"type": "text", "text": "două produse."},
        ],
        stop_reason="tool_use",
    )

    *_, result = await collect(provider_with(fake_client([message_start()], final)))

    assert result.text == "Am găsit două produse."


async def test_no_text_no_tool_calls() -> None:
    final = message([THINKING], stop_reason="end_turn", output_tokens=9)

    items = await collect(provider_with(fake_client([message_start()], final)))

    result = items[-1]
    assert isinstance(result, LlmResult)
    assert result.text == ""
    assert result.tool_calls == []
    assert not any(isinstance(item, TextDelta) for item in items)


# --- stop reasons are reported, never acted on (A4) -----------------------------------


@pytest.mark.parametrize(
    ("stop_reason", "stop_details", "category"),
    [
        (
            "refusal",
            {"type": "refusal", "category": "cyber", "explanation": "x"},
            "cyber",
        ),
        ("refusal", {"type": "refusal", "category": None, "explanation": None}, None),
        ("max_tokens", None, None),
        ("end_turn", None, None),
    ],
    ids=["refusal-category", "refusal-no-category", "max_tokens", "end_turn"],
)
async def test_refusal_is_reported(
    stop_reason: str, stop_details: dict[str, Any] | None, category: str | None
) -> None:
    final = message(
        [{"type": "text", "text": "Nu pot"}],
        stop_reason=stop_reason,
        stop_details=stop_details,
        output_tokens=4096 if stop_reason == "max_tokens" else 5,
    )
    events = [message_start(), message_delta(5, stop_reason)]

    *_, result = await collect(provider_with(fake_client(events, final)))

    assert isinstance(result, LlmResult)
    assert result.stop_reason == stop_reason
    assert result.refusal_category == category


# --- errors (A4) ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cls", "status"),
    [
        (anthropic.RateLimitError, 429),
        (anthropic.APIStatusError, 529),
        (anthropic.AuthenticationError, 401),
        (anthropic.InternalServerError, 500),
    ],
)
async def test_errors_are_wrapped(
    cls: type[anthropic.APIStatusError], status: int
) -> None:
    client = fake_client(enter_error=status_error(cls, status))

    with pytest.raises(LlmError) as raised:
        await collect(provider_with(client))

    message_text = str(raised.value)
    assert message_text == f"anthropic {cls.__name__} ({status})"
    assert "leak" not in message_text
    assert "x-api-key" not in message_text
    # `from None`: the SDK error (and its message) is not chained.
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__ is True


async def test_connection_error_mid_stream_keeps_reported_usage() -> None:
    request = httpx2.Request("POST", URL)
    events = [
        message_start(120, 1),
        *text_events(0, "Bu", "Bu"),
        anthropic.APIConnectionError(message=SDK_MESSAGE, request=request),
    ]
    items: list[Any] = []

    with pytest.raises(LlmError) as raised:
        await collect(provider_with(fake_client(events)), items=items)

    assert str(raised.value) == "anthropic APIConnectionError"
    assert raised.value.__cause__ is None
    # What was yielded stays yielded: the caller can record the usage.
    assert [type(item) for item in items] == [UsageReport, TextDelta]
    assert (items[0].input_tokens, items[0].output_tokens) == (120, 1)


async def test_invalid_tool_json_becomes_llm_error() -> None:
    """The SDK raises ValueError from the iterator on tool JSON it cannot parse."""
    events = [
        message_start(80, 1),
        message_delta(12, "tool_use"),
        ValueError("Unable to parse tool parameter JSON from model: {'pro"),
    ]
    items: list[Any] = []

    with pytest.raises(LlmError) as raised:
        await collect(provider_with(fake_client(events)), items=items)

    assert str(raised.value) == "anthropic invalid tool input"
    assert [type(item) for item in items] == [UsageReport, UsageReport]
    assert (items[-1].input_tokens, items[-1].output_tokens) == (80, 12)


async def test_error_before_any_event_yields_nothing() -> None:
    client = fake_client(enter_error=status_error(anthropic.RateLimitError, 429))
    items: list[Any] = []

    with pytest.raises(LlmError):
        await collect(provider_with(client), items=items)

    assert items == []


async def test_no_retry_of_its_own() -> None:
    client = fake_client(enter_error=status_error(anthropic.InternalServerError, 500))

    with pytest.raises(LlmError):
        await collect(provider_with(client))

    assert len(client.messages.requests) == 1


# --- PATTERN-019: the guard -----------------------------------------------------------


async def test_real_client_is_guarded() -> None:
    # Built in __init__ or on the first call: either way the guard fires.
    with pytest.raises(pytest.fail.Exception, match="real Anthropic client"):
        provider = AnthropicLlmProvider(api_key="test-key-not-real", model=LLM_MODEL)
        await collect(provider)


def test_both_client_names_are_guarded() -> None:
    assert llm.AsyncAnthropic is anthropic.AsyncAnthropic
    with pytest.raises(pytest.fail.Exception, match="real Anthropic client"):
        anthropic.AsyncAnthropic(api_key="test-key-not-real")


def test_no_key_in_env() -> None:
    assert "ANTHROPIC_API_KEY" not in os.environ


# --- the stub (tests/stubs.py) --------------------------------------------------------


async def test_the_stub_is_a_provider() -> None:
    result = LlmResult(
        content=[TEXT],
        text="Bună ziua",
        tool_calls=[],
        stop_reason="end_turn",
        refusal_category=None,
        input_tokens=10,
        output_tokens=3,
    )
    stub = StubLlmProvider(
        [UsageReport(input_tokens=10, output_tokens=1), TextDelta(text="Bună"), result]
    )
    provider: LlmProvider = stub

    items = await collect(provider)

    assert items[-1] is result
    assert [type(item) for item in items] == [UsageReport, TextDelta, LlmResult]
    [call] = stub.calls
    assert (call.system, call.messages, call.tools, call.max_tokens) == (
        SYSTEM,
        MESSAGES,
        TOOLS,
        MAX_TOKENS,
    )


# --- GH-21 A3: structured output and tool_choice, sent only when given -------------

REPLY_FORMAT_EXAMPLE = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {"speech": {"type": "string"}},
        "required": ["speech"],
        "additionalProperties": False,
    },
}


async def test_output_format_and_tool_choice_sent_when_given() -> None:
    """tool-use.md "Using Both Together": `output_config={"format": …}` next to
    `tools`; tool-use-concepts.md "Tool Choice Options": `{"type": "none"}`."""
    events, final = tool_use_script()
    client = fake_client(events, final)

    async for _ in provider_with(client).stream(
        system=SYSTEM,
        messages=MESSAGES,
        tools=TOOLS,
        max_tokens=MAX_TOKENS,
        output_format=REPLY_FORMAT_EXAMPLE,
        tool_choice={"type": "none"},
    ):
        pass

    assert client.messages.requests == [
        {
            "model": LLM_MODEL,
            "max_tokens": 4096,
            "system": SYSTEM,
            "messages": MESSAGES,
            "tools": TOOLS,
            "output_config": {"format": REPLY_FORMAT_EXAMPLE},
            "tool_choice": {"type": "none"},
        }
    ]


@pytest.mark.parametrize(
    ("output_format", "tool_choice", "extra"),
    [
        (
            REPLY_FORMAT_EXAMPLE,
            None,
            {"output_config": {"format": REPLY_FORMAT_EXAMPLE}},
        ),
        (None, {"type": "none"}, {"tool_choice": {"type": "none"}}),
        (None, None, {}),
    ],
    ids=["format-only", "tool-choice-only", "neither"],
)
async def test_each_key_only_when_given(
    output_format: dict[str, Any] | None,
    tool_choice: dict[str, Any] | None,
    extra: dict[str, Any],
) -> None:
    events, final = tool_use_script()
    client = fake_client(events, final)

    async for _ in provider_with(client).stream(
        system=SYSTEM,
        messages=MESSAGES,
        tools=TOOLS,
        max_tokens=MAX_TOKENS,
        output_format=output_format,
        tool_choice=tool_choice,
    ):
        pass

    [request] = client.messages.requests
    assert request == {
        "model": LLM_MODEL,
        "max_tokens": 4096,
        "system": SYSTEM,
        "messages": MESSAGES,
        "tools": TOOLS,
        **extra,
    }


async def test_the_stub_records_format_and_tool_choice() -> None:
    result = LlmResult(
        content=[TEXT],
        text="Bună ziua",
        tool_calls=[],
        stop_reason="end_turn",
        refusal_category=None,
        input_tokens=10,
        output_tokens=3,
    )
    stub = StubLlmProvider([result])

    async for _ in stub.stream(
        system=SYSTEM,
        messages=MESSAGES,
        tools=TOOLS,
        max_tokens=MAX_TOKENS,
        output_format=REPLY_FORMAT_EXAMPLE,
        tool_choice={"type": "none"},
    ):
        pass
    await collect(stub)  # a call without them records None

    first, second = stub.calls
    assert first.output_format == REPLY_FORMAT_EXAMPLE
    assert first.tool_choice == {"type": "none"}
    assert (second.output_format, second.tool_choice) == (None, None)
