"""Test doubles for paid providers (PATTERN-012): tests inject them, no env picks."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.indexing.embeddings import EMBEDDING_DIM, EmbeddingResult

MODEL = "text-embedding-3-small"
LLM_MODEL = "claude-haiku-5-5"


def stub_vector(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """A deterministic vector from the text's SHA-256; different texts differ."""
    digest = hashlib.sha256(text.encode()).digest()
    return [((digest[i % len(digest)] + i) % 251) / 256 for i in range(dim)]


class StubEmbeddingProvider:
    """Records every call's texts; returns deterministic vectors, never calls out.

    `fail_with` is raised after the call is recorded (a provider error); `gate` holds
    the call open until it is set; `dim` other than 1536 returns wrong-size vectors.
    `aliases` maps a sent text to the text whose vector it gets (GH-14 N10), so a
    query can land on a chosen chunk; `calls` still records the text as sent.
    """

    provider: str = "openai"

    def __init__(
        self,
        *,
        model: str = MODEL,
        total_tokens: int = 100,
        dim: int = EMBEDDING_DIM,
        fail_with: BaseException | None = None,
        gate: asyncio.Event | None = None,
        aliases: Mapping[str, str] | None = None,
    ) -> None:
        self.model = model
        self.total_tokens = total_tokens
        self.dim = dim
        self.fail_with = fail_with
        self.gate = gate
        self.aliases = dict(aliases or {})
        self.calls: list[list[str]] = []

    @property
    def texts(self) -> list[str]:
        """Every text sent, over all calls."""
        return [text for call in self.calls for text in call]

    async def embed(self, texts: Sequence[str]) -> EmbeddingResult:
        self.calls.append(list(texts))
        if self.gate is not None:
            await self.gate.wait()
        if self.fail_with is not None:
            raise self.fail_with
        return EmbeddingResult(
            vectors=[
                stub_vector(self.aliases.get(text, text), self.dim) for text in texts
            ],
            total_tokens=self.total_tokens,
        )


# --- GH-20: the LLM (PATTERN-012) -----------------------------------------------------


@dataclass(frozen=True)
class LlmCall:
    """The arguments of one `stream(...)` call, as the stub received them."""

    system: str
    messages: list[Any]
    tools: list[Any]
    max_tokens: int
    output_format: Any = None  # GH-21 A3: None when the caller did not send one
    tool_choice: Any = None


class StubLlmProvider:
    """A scripted `LlmProvider`: never calls out, records every call.

    Each call plays the next turn of the script; calls past the end replay the last
    turn. A turn is a sequence of stream items (`TextDelta`, `UsageReport`,
    `LlmResult`, built by the test) in which an exception is raised where it stands,
    so a stream can fail before any item, after a usage report or partway through.
    `gate` holds every call open before its first item. The stub imports nothing from
    `app.agent`, so it loads before the agent package exists.
    """

    provider: str = "anthropic"

    def __init__(
        self,
        *turns: Sequence[Any],
        model: str = LLM_MODEL,
        gate: asyncio.Event | None = None,
    ) -> None:
        self.model = model
        self.turns = [list(turn) for turn in turns] or [[]]
        self.gate = gate
        self.calls: list[LlmCall] = []
        self.unfinished = 0  # streams that raised or were closed before their end

    def stream(
        self,
        *,
        system: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        max_tokens: int,
        output_format: Mapping[str, Any] | None = None,
        tool_choice: Mapping[str, Any] | None = None,
    ) -> AsyncIterator[Any]:
        self.calls.append(
            LlmCall(
                system,
                list(messages),
                list(tools),
                max_tokens,
                output_format=output_format,
                tool_choice=tool_choice,
            )
        )
        turn = self.turns[min(len(self.calls), len(self.turns)) - 1]
        return self._play(turn)

    async def _play(self, turn: Sequence[Any]) -> AsyncIterator[Any]:
        finished = False
        try:
            if self.gate is not None:
                await self.gate.wait()
            for item in turn:
                if isinstance(item, BaseException):
                    raise item
                yield item
            finished = True
        finally:
            if not finished:
                self.unfinished += 1
