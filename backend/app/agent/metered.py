"""The metered LLM call and the utterance check (GH-20 B1, B3, N1, N2, N4, A5–A7;
D-019, PATTERN-005, PATTERN-011, PATTERN-018).

Before a paid call: the configuration and the global cap; at a cap, the fixed limit
text and no call. After it: two usage_ledger rows (`llm_input`, `llm_output`),
committed in a session of their own at once. The per-user cap is checked once per
utterance by `check_utterance_caps`, not per call. Messages name a variable, never
its value.
"""

import os
from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.llm import (
    MAX_TOKENS,
    PRICE_INPUT_VARIABLE,
    PRICE_OUTPUT_VARIABLE,
    LlmProvider,
    LlmResult,
    TextDelta,
    UsageReport,
)
from app.agent.texts import LIMIT_REACHED
from app.usage.ledger import (
    ConfigError,
    daily_cap_eur,
    estimate_cost_eur,
    record,
    spent_today_eur,
    unit_price_eur,
    user_daily_message_cap,
    user_messages_today,
)


class LlmConfigError(ConfigError):
    """No LLM call: the model, the key, a price or the cap is unset or invalid."""


@dataclass(frozen=True)
class LimitReached:
    """A cap is reached: send `text` verbatim, make no paid call (D-019)."""

    text: str


def _llm_prices_and_cap(env: Mapping[str, str]) -> tuple[Decimal, Decimal, Decimal]:
    """Input price, output price, cap; the first problem wins (A6)."""
    if not env.get("LLM_MODEL", "").strip():
        raise LlmConfigError("LLM_MODEL is not set")
    if not env.get("ANTHROPIC_API_KEY", "").strip():
        raise LlmConfigError("ANTHROPIC_API_KEY is not set")
    try:
        return (
            unit_price_eur(env, PRICE_INPUT_VARIABLE),
            unit_price_eur(env, PRICE_OUTPUT_VARIABLE),
            daily_cap_eur(env),
        )
    except ConfigError as exc:
        raise LlmConfigError(str(exc)) from None


async def check_utterance_caps(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    env: Mapping[str, str] = os.environ,
) -> LimitReached | None:
    """Once per utterance, before it is stored and before any paid call (B3).

    Per user first (today's role-`user` messages ≥ the cap), then the global spend,
    so an over-budget day blocks the utterance before speech-to-text too. With 99
    stored, the 100th passes; with 100 stored, the 101st gets the limit text. An
    invalid cap raises `ConfigError` (fails closed). Writes nothing.
    """
    user_cap = user_daily_message_cap(env)
    cap = daily_cap_eur(env)
    async with sessionmaker() as session:
        if await user_messages_today(session, user_id) >= user_cap:
            return LimitReached(text=LIMIT_REACHED)
        if await spent_today_eur(session) >= cap:
            return LimitReached(text=LIMIT_REACHED)
    return None


async def metered_llm_stream(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    provider: LlmProvider,
    user_id: int,
    system: str,
    messages: Sequence[Mapping[str, Any]],
    tools: Sequence[Mapping[str, Any]],
    output_format: Mapping[str, Any] | None = None,
    tool_choice: Mapping[str, Any] | None = None,
    env: Mapping[str, str] = os.environ,
) -> AsyncGenerator[TextDelta | LlmResult | LimitReached, None]:
    """One LLM call behind the caps: text deltas, then the result; or `LimitReached`.

    The two ledger rows are committed before the result is yielded, from its usage.
    When the stream fails or the consumer closes it early, they are written from the
    last usage report, then the error goes on as it came; nothing reported (the call
    failed before it started) means no rows. Never two pairs. A started call is
    always recorded, so concurrent turns can pass the cap together (N2).
    `output_format` and `tool_choice` go to the provider as given (GH-21 A3).

    Consume it with `contextlib.aclosing(...)`, so an early exit records at once. The
    rows are written in `finally`: a second cancellation while they are written
    skips them, so do not cancel twice.
    """
    input_price, output_price, cap = _llm_prices_and_cap(env)
    async with sessionmaker() as session:
        spent = await spent_today_eur(session)
    if spent >= cap:
        yield LimitReached(text=LIMIT_REACHED)
        return

    async def write_rows(input_tokens: int, output_tokens: int) -> None:
        async with sessionmaker() as ledger, ledger.begin():
            for operation, units, price in (
                ("llm_input", input_tokens, input_price),
                ("llm_output", output_tokens, output_price),
            ):
                await record(
                    ledger,
                    provider=provider.provider,
                    operation=operation,
                    units=units,
                    estimated_cost_eur=estimate_cost_eur(units, price),
                    user_id=user_id,
                )

    items = provider.stream(
        system=system,
        messages=messages,
        tools=tools,
        max_tokens=MAX_TOKENS,
        output_format=output_format,
        tool_choice=tool_choice,
    )
    last_report: UsageReport | None = None
    recorded = False
    try:
        async for item in items:
            if isinstance(item, UsageReport):
                last_report = item
            elif isinstance(item, LlmResult):
                # Set first: a failed write never leads to a second pair.
                recorded = True
                await write_rows(item.input_tokens, item.output_tokens)
                yield item
            else:
                yield item
    finally:
        # Close the provider's stream (and its HTTP response) before writing.
        aclose = getattr(items, "aclose", None)
        if aclose is not None:
            await aclose()
        if not recorded and last_report is not None:
            recorded = True
            await write_rows(last_report.input_tokens, last_report.output_tokens)
