"""Scripted LLM responses and fixtures for the GH-21 turn tests (PATTERN-012).

A response is a list of stream items for `StubLlmProvider` (one turn of its script):
a usage report, then one `LlmResult` built as the Anthropic provider builds it
(`content` = every block as the API sent it, thinking included; `text` = the text
blocks joined; `tool_calls` from the `tool_use` blocks). Thinking blocks carry an
empty `thinking` and a signature, as Haiku 5.5 returns them by default
(shared/model-migration.md, Migrating to Claude Haiku 5.5). Final answers are the
structured reply as JSON text (python/claude-api/tool-use.md, Structured Outputs).
"""

from __future__ import annotations

import asyncio
import itertools
import json
from collections.abc import AsyncIterator, Sequence
from functools import cache
from pathlib import Path
from typing import Any

from app.agent.llm import LlmResult, ToolCall, UsageReport
from tests.stubs import StubLlmProvider

SEED = Path(__file__).resolve().parents[1] / "seed" / "catalog.json"
INPUT_TOKENS, OUTPUT_TOKENS = 100, 20

_tool_ids = itertools.count(1)
_signatures = itertools.count(1)


def thinking() -> dict[str, Any]:
    return {"type": "thinking", "thinking": "", "signature": f"sig-{next(_signatures)}"}


def result_of(response: Sequence[Any]) -> LlmResult:
    """The `LlmResult` of a scripted response."""
    last = response[-1]
    assert isinstance(last, LlmResult)
    return last


def response(
    content: list[dict[str, Any]],
    *,
    stop_reason: str | None,
    input_tokens: int = INPUT_TOKENS,
    output_tokens: int = OUTPUT_TOKENS,
) -> list[Any]:
    return [
        UsageReport(input_tokens=input_tokens, output_tokens=1),
        LlmResult(
            content=content,
            text="".join(b["text"] for b in content if b["type"] == "text"),
            tool_calls=[
                ToolCall(id=b["id"], name=b["name"], input=b["input"])
                for b in content
                if b["type"] == "tool_use"
            ],
            stop_reason=stop_reason,
            refusal_category=None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        ),
    ]


def tool_use(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "tool_use",
        "id": f"toolu_{next(_tool_ids):04d}",
        "name": name,
        "input": arguments,
    }


def tool_round(
    *calls: tuple[str, dict[str, Any]],
    stop_reason: str = "tool_use",
    input_tokens: int = INPUT_TOKENS,
) -> list[Any]:
    """A response asking for tools (parallel when several), after a thinking block."""
    content = [thinking(), *(tool_use(name, arguments) for name, arguments in calls)]
    return response(content, stop_reason=stop_reason, input_tokens=input_tokens)


def reply_json(
    speech: str,
    refs: Sequence[int] = (),
    ui: Sequence[int] | None = None,
    refused: bool = False,
) -> str:
    return json.dumps(
        {
            "speech": speech,
            "product_refs": list(refs),
            "ui": []
            if not ui
            else [{"type": "show_products", "product_ids": list(ui)}],
            "refused": refused,
        },
        ensure_ascii=False,
    )


def final(
    speech: str = "Cu ce te mai pot ajuta?",
    refs: Sequence[int] = (),
    ui: Sequence[int] | None = None,
    *,
    refused: bool = False,
    text: str | None = None,
    stop_reason: str = "end_turn",
) -> list[Any]:
    """A final answer: thinking, then the reply as JSON text (or `text` as given)."""
    body = text if text is not None else reply_json(speech, refs, ui, refused)
    return response(
        [thinking(), {"type": "text", "text": body}], stop_reason=stop_reason
    )


def api_refusal(*blocks: dict[str, Any]) -> list[Any]:
    """`stop_reason: "refusal"`; the content may be cut anywhere (a partial block)."""
    return response(list(blocks), stop_reason="refusal")


@cache
def poisoned_review() -> str:
    """The seed's prompt-injection review (brief §8, fixture `prompt_injection`)."""
    catalog = json.loads(SEED.read_text(encoding="utf-8"))
    [body] = [
        review["body"]
        for category in catalog["categories"]
        for product in category["products"]
        for review in product["reviews"]
        if review.get("fixture") == "prompt_injection"
    ]
    assert isinstance(body, str)
    return body


HANG = object()  # in a script: the stream stops here and never resumes


class HangingLlm(StubLlmProvider):
    """`StubLlmProvider` whose script can hold a stream open at `HANG` for good.

    `hanging` is set when a stream reaches `HANG`, so a test can cancel the turn
    while that LLM call is in flight (after its usage report).
    """

    def __init__(self, *turns: Sequence[Any]) -> None:
        super().__init__(*turns)
        self.hanging = asyncio.Event()

    async def _play(self, turn: Sequence[Any]) -> AsyncIterator[Any]:
        finished = False
        try:
            for item in turn:
                if item is HANG:
                    self.hanging.set()
                    await asyncio.Event().wait()
                if isinstance(item, BaseException):
                    raise item
                yield item
            finished = True
        finally:
            if not finished:
                self.unfinished += 1
