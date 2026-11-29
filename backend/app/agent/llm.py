"""LLM providers (PATTERN-012, D-007; GH-20 N3, A3, A4): an interface and Anthropic.

One streaming call per `stream(...)`: text deltas and usage reports as they arrive,
then one `LlmResult`. No cost check, no ledger row and no retry here: the metered
call (`app.agent.metered`) does the first two, GH-21 decides about the third. Tests
inject a stub (`tests/stubs.py`) or a fake client; the real client is never built in
a test (PATTERN-019).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import anthropic
from anthropic import AsyncAnthropic as AsyncAnthropic

# Output tokens per call, thinking included (gate B, A3).
MAX_TOKENS = 4096
# Seconds per request; the SDK's own retries stay at their default (as GH-13 A10).
ANTHROPIC_TIMEOUT_SECONDS = 60
# EUR per 1M tokens (PATTERN-011): read by the metered call.
PRICE_INPUT_VARIABLE = "PRICE_ANTHROPIC_INPUT_EUR_PER_1M_TOKENS"
PRICE_OUTPUT_VARIABLE = "PRICE_ANTHROPIC_OUTPUT_EUR_PER_1M_TOKENS"


class LlmError(Exception):
    """A failed LLM call; the message never quotes the provider."""


@dataclass(frozen=True)
class TextDelta:
    """One text fragment, in order."""

    text: str


@dataclass(frozen=True)
class UsageReport:
    """Usage as reported so far: input from the start, output cumulative."""

    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: Any


@dataclass(frozen=True)
class LlmResult:
    """The last stream item.

    `content` keeps every block as the API sent it (thinking included): the caller
    sends it back unchanged with the tool results. `stop_reason` is reported, never
    acted on here.
    """

    content: list[dict[str, Any]]
    text: str
    tool_calls: list[ToolCall]
    stop_reason: str | None
    refusal_category: str | None
    input_tokens: int
    output_tokens: int


StreamItem = TextDelta | UsageReport | LlmResult


class LlmProvider(Protocol):
    provider: str  # the usage_ledger value
    model: str

    def stream(
        self,
        *,
        system: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        max_tokens: int,
        output_format: Mapping[str, Any] | None = None,
        tool_choice: Mapping[str, Any] | None = None,
    ) -> AsyncIterator[StreamItem]: ...


class AnthropicLlmProvider:
    provider = "anthropic"

    def __init__(
        self, api_key: str, model: str, client: AsyncAnthropic | None = None
    ) -> None:
        self.model = model
        self._client = client or AsyncAnthropic(
            api_key=api_key, timeout=ANTHROPIC_TIMEOUT_SECONDS
        )

    async def stream(
        self,
        *,
        system: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        max_tokens: int,
        output_format: Mapping[str, Any] | None = None,
        tool_choice: Mapping[str, Any] | None = None,
    ) -> AsyncIterator[StreamItem]:
        """One request; nothing else is sent (no thinking or sampling settings, A3).

        `output_format` (structured output, sent as `output_config.format`) and
        `tool_choice` are added only when given (GH-21 A3).

        Items already yielded stay yielded when the call fails, so the caller can
        record the usage reported before the error.
        """
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": list(messages),
        }
        if tools:
            request["tools"] = list(tools)
        if output_format is not None:
            request["output_config"] = {"format": dict(output_format)}
        if tool_choice is not None:
            request["tool_choice"] = dict(tool_choice)
        try:
            async with self._client.messages.stream(**request) as stream:
                input_tokens = 0
                async for event in stream:
                    if event.type == "message_start":
                        usage = event.message.usage
                        input_tokens = usage.input_tokens
                        yield UsageReport(input_tokens, usage.output_tokens)
                    elif event.type == "text":
                        yield TextDelta(event.text)
                    elif event.type == "message_delta":
                        yield UsageReport(input_tokens, event.usage.output_tokens)
                final = await stream.get_final_message()
        except anthropic.APIError as exc:
            # The SDK message can quote a masked key: keep the class and status only.
            status = getattr(exc, "status_code", None)
            suffix = f" ({status})" if status is not None else ""
            raise LlmError(f"anthropic {type(exc).__name__}{suffix}") from None
        except ValueError:
            # Tool input JSON the SDK cannot parse, raised from the iterator.
            raise LlmError("anthropic invalid tool input") from None
        yield _result(final)


def _result(final: anthropic.types.Message) -> LlmResult:
    details = final.stop_details
    return LlmResult(
        content=[block.to_dict() for block in final.content],
        text="".join(block.text for block in final.content if block.type == "text"),
        tool_calls=[
            ToolCall(id=block.id, name=block.name, input=block.input)
            for block in final.content
            if block.type == "tool_use"
        ],
        stop_reason=final.stop_reason,
        refusal_category=details.category if details is not None else None,
        input_tokens=final.usage.input_tokens,
        output_tokens=final.usage.output_tokens,
    )
