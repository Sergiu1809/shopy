"""The metered LLM call: config, the global cap, two ledger rows, the fixed limit text
(GH-20 B1, N1, N2, N4, A5, A6; D-019, PATTERN-005, PATTERN-011, PATTERN-018).

`metered_llm_stream(sessionmaker, provider=stub, user_id=…, system=…, messages=…,
tools=…, env=LLM_ENV)` on a committed database per test (`indexing_db`): the ledger
rows commit in their own session, so they are read back from another session, as
any caller would see them. The provider is always `StubLlmProvider`; `stub.calls ==
[]` proves no paid call. Brief test 22 at this level: `test_22_global_cap_no_call`.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from decimal import Decimal
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent import texts
from app.agent.llm import MAX_TOKENS, LlmError, LlmResult, TextDelta, UsageReport
from app.agent.metered import LimitReached, LlmConfigError, metered_llm_stream
from app.usage.ledger import ConfigError
from tests.indexing_data import add_ledger, ledger_rows
from tests.llm_data import (
    CAP,
    LIMIT_TEXT,
    LLM_ENV,
    PRICE_INPUT,
    PRICE_OUTPUT,
    START_OF_DAY,
    llm_env,
    make_user,
)
from tests.stubs import StubLlmProvider

Sessionmaker = async_sessionmaker[AsyncSession]
SYSTEM = "Ești asistentul magazinului."
MESSAGES = [{"role": "user", "content": "Vreau un hanorac"}]
TOOLS = [{"name": "get_product", "description": "x", "input_schema": {}}]
# 0.92 and 4.6 EUR per 1M tokens (LLM_ENV).
INPUT_TOKENS, OUTPUT_TOKENS = 1200, 300
INPUT_COST = Decimal("0.00110400")  # 1200 × 0.92 / 1M
OUTPUT_COST = Decimal("0.00138000")  # 300 × 4.6 / 1M


def result(
    input_tokens: int = INPUT_TOKENS,
    output_tokens: int = OUTPUT_TOKENS,
    text: str = "Bună ziua",
) -> LlmResult:
    return LlmResult(
        content=[{"type": "text", "text": text}],
        text=text,
        tool_calls=[],
        stop_reason="end_turn",
        refusal_category=None,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def usage(input_tokens: int, output_tokens: int) -> UsageReport:
    return UsageReport(input_tokens=input_tokens, output_tokens=output_tokens)


def delta(text: str) -> TextDelta:
    return TextDelta(text=text)


def full_turn(
    input_tokens: int = INPUT_TOKENS, output_tokens: int = OUTPUT_TOKENS
) -> list[Any]:
    """A turn as the provider streams it: reports differ from the final usage."""
    return [
        usage(INPUT_TOKENS, 1),
        delta("Bună"),
        delta(" ziua"),
        usage(INPUT_TOKENS, 250),
        result(input_tokens, output_tokens),
    ]


def stream(
    sm: Sessionmaker,
    stub: StubLlmProvider,
    user_id: int,
    env: dict[str, str] = LLM_ENV,
) -> AsyncGenerator[Any, None]:
    """The metered call as GH-21 consumes it (an async generator, `aclosing`)."""
    return cast(
        AsyncGenerator[Any, None],
        metered_llm_stream(
            sm,
            provider=stub,
            user_id=user_id,
            system=SYSTEM,
            messages=MESSAGES,
            tools=TOOLS,
            env=env,
        ),
    )


async def run(
    sm: Sessionmaker,
    stub: StubLlmProvider,
    user_id: int,
    env: dict[str, str] = LLM_ENV,
    items: list[Any] | None = None,
) -> list[Any]:
    found = items if items is not None else []
    async with aclosing(stream(sm, stub, user_id, env)) as metered:
        async for item in metered:
            found.append(item)
    return found


def llm_rows(rows: Sequence[Any]) -> list[tuple[Any, ...]]:
    """(user_id, provider, operation, units, cost) of the LLM rows, by operation."""
    return sorted(
        (r.user_id, r.provider, r.operation, r.units, r.estimated_cost_eur)
        for r in rows
        if r.operation.startswith("llm_")
    )


def expected_rows(
    user_id: int, input_tokens: int, output_tokens: int
) -> list[tuple[Any, ...]]:
    return [
        (
            user_id,
            "anthropic",
            "llm_input",
            input_tokens,
            (Decimal(input_tokens) * Decimal("0.92") / 1_000_000).quantize(
                Decimal("0.00000001")
            ),
        ),
        (
            user_id,
            "anthropic",
            "llm_output",
            output_tokens,
            (Decimal(output_tokens) * Decimal("4.6") / 1_000_000).quantize(
                Decimal("0.00000001")
            ),
        ),
    ]


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def user_id(sm: Sessionmaker) -> int:
    return await make_user(sm)


# --- the fixed text (B1, PATTERN-005) -------------------------------------------------


def test_limit_text() -> None:
    assert texts.LIMIT_REACHED == (
        "Asistentul nu mai poate răspunde astăzi: limita zilnică a fost atinsă."
        " Încearcă din nou mâine."
    )
    assert texts.LIMIT_REACHED == LIMIT_TEXT


def test_error_types() -> None:
    assert issubclass(LlmConfigError, ConfigError)
    assert LimitReached(text=LIMIT_TEXT).text == LIMIT_TEXT


# --- a successful call (N1, A5, PATTERN-018) ------------------------------------------


async def test_rows_after_call(sm: Sessionmaker, user_id: int) -> None:
    stub = StubLlmProvider(full_turn())
    seen_at_result: list[Any] = []
    items: list[Any] = []

    async with aclosing(stream(sm, stub, user_id)) as metered:
        async for item in metered:
            items.append(item)
            if isinstance(item, LlmResult):
                # Read from another session the moment the result arrives.
                seen_at_result = await ledger_rows(sm)

    # Text deltas forwarded in order; usage reports kept back; the result last.
    assert [type(i) for i in items] == [TextDelta, TextDelta, LlmResult]
    assert [i.text for i in items[:2]] == ["Bună", " ziua"]
    assert items[-1].text == "Bună ziua"
    # Two committed rows from the result's usage (not the last report), before it.
    assert llm_rows(seen_at_result) == [
        (user_id, "anthropic", "llm_input", INPUT_TOKENS, INPUT_COST),
        (user_id, "anthropic", "llm_output", OUTPUT_TOKENS, OUTPUT_COST),
    ]
    assert len(seen_at_result) == 2
    assert llm_rows(await ledger_rows(sm)) == llm_rows(seen_at_result)


async def test_the_provider_gets_the_call(sm: Sessionmaker, user_id: int) -> None:
    stub = StubLlmProvider(full_turn())

    await run(sm, stub, user_id)

    [call] = stub.calls
    assert call.system == SYSTEM
    assert call.messages == MESSAGES
    assert call.tools == TOOLS
    assert call.max_tokens == MAX_TOKENS == 4096


async def test_format_and_tool_choice_pass_through(
    sm: Sessionmaker, user_id: int
) -> None:
    """GH-21 A3: both reach the provider as given; without them, None (not sent)."""
    output_format = {"type": "json_schema", "schema": {"type": "object"}}
    stub = StubLlmProvider(full_turn())

    async with aclosing(
        cast(
            AsyncGenerator[Any, None],
            metered_llm_stream(
                sm,
                provider=stub,
                user_id=user_id,
                system=SYSTEM,
                messages=MESSAGES,
                tools=TOOLS,
                output_format=output_format,
                tool_choice={"type": "none"},
                env=LLM_ENV,
            ),
        )
    ) as metered:
        async for _ in metered:
            pass
    await run(sm, stub, user_id)

    first, second = stub.calls
    assert first.output_format == output_format
    assert first.tool_choice == {"type": "none"}
    assert (first.system, first.messages, first.tools) == (SYSTEM, MESSAGES, TOOLS)
    assert (second.output_format, second.tool_choice) == (None, None)


async def test_each_call_writes_its_own_pair(sm: Sessionmaker, user_id: int) -> None:
    stub = StubLlmProvider(full_turn(), full_turn(input_tokens=2000, output_tokens=10))

    await run(sm, stub, user_id)
    await run(sm, stub, user_id)

    assert len(stub.calls) == 2
    assert llm_rows(await ledger_rows(sm)) == sorted(
        expected_rows(user_id, INPUT_TOKENS, OUTPUT_TOKENS)
        + expected_rows(user_id, 2000, 10)
    )


async def test_closing_after_the_result_writes_no_second_pair(
    sm: Sessionmaker, user_id: int
) -> None:
    stub = StubLlmProvider(full_turn())

    async with aclosing(stream(sm, stub, user_id)) as metered:
        async for item in metered:
            if isinstance(item, LlmResult):
                break

    assert len(await ledger_rows(sm)) == 2


# --- configuration (A6): the first problem wins, no call, no row ----------------------


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"LLM_MODEL": None}, "LLM_MODEL is not set"),
        ({"LLM_MODEL": "  "}, "LLM_MODEL is not set"),
        ({"ANTHROPIC_API_KEY": None}, "ANTHROPIC_API_KEY is not set"),
        ({"ANTHROPIC_API_KEY": ""}, "ANTHROPIC_API_KEY is not set"),
        ({PRICE_INPUT: None}, f"{PRICE_INPUT} is not set"),
        ({PRICE_INPUT: "abc"}, f"{PRICE_INPUT} is invalid"),
        ({PRICE_INPUT: "0"}, f"{PRICE_INPUT} is invalid"),
        ({PRICE_INPUT: "-0.5"}, f"{PRICE_INPUT} is invalid"),
        ({PRICE_OUTPUT: ""}, f"{PRICE_OUTPUT} is not set"),
        ({PRICE_OUTPUT: "NaN"}, f"{PRICE_OUTPUT} is invalid"),
        ({PRICE_OUTPUT: "0"}, f"{PRICE_OUTPUT} is invalid"),
        ({CAP: "x"}, f"{CAP} is invalid"),
        ({CAP: "-1"}, f"{CAP} is invalid"),
        # The first problem wins: model, key, input price, output price, cap.
        ({"LLM_MODEL": None, "ANTHROPIC_API_KEY": None}, "LLM_MODEL is not set"),
        (
            {"ANTHROPIC_API_KEY": None, PRICE_INPUT: None},
            "ANTHROPIC_API_KEY is not set",
        ),
        ({PRICE_INPUT: "x", PRICE_OUTPUT: None}, f"{PRICE_INPUT} is invalid"),
        ({PRICE_OUTPUT: None, CAP: "x"}, f"{PRICE_OUTPUT} is not set"),
    ],
)
async def test_config_errors(
    sm: Sessionmaker, user_id: int, overrides: dict[str, str | None], message: str
) -> None:
    stub = StubLlmProvider(full_turn())

    with pytest.raises(LlmConfigError) as raised:
        await run(sm, stub, user_id, llm_env(**overrides))

    assert str(raised.value) == message  # the name, never a value
    assert stub.calls == []
    assert await ledger_rows(sm) == []


async def test_unset_cap_defaults_to_one_euro(sm: Sessionmaker, user_id: int) -> None:
    await add_ledger(sm, "0.99")
    stub = StubLlmProvider(full_turn())

    await run(sm, stub, user_id, llm_env(**{CAP: None}))
    assert len(stub.calls) == 1

    await add_ledger(sm, "0.01")
    items = await run(sm, stub, user_id, llm_env(**{CAP: None}))

    assert [type(i) for i in items] == [LimitReached]
    assert len(stub.calls) == 1


# --- the global cap: brief test 22 at the metered level (D-019, N4) -------------------


@pytest.mark.parametrize("spent", ["1", "1.5"], ids=["at", "over"])
async def test_22_global_cap_no_call(
    sm: Sessionmaker, user_id: int, spent: str
) -> None:
    await add_ledger(sm, spent)
    before = await ledger_rows(sm)
    stub = StubLlmProvider(full_turn())

    items = await run(sm, stub, user_id)

    assert len(items) == 1
    [limit] = items
    assert isinstance(limit, LimitReached)
    assert limit.text == LIMIT_TEXT
    assert stub.calls == []
    assert await ledger_rows(sm) == before


async def test_cap_counts_every_provider(sm: Sessionmaker, user_id: int) -> None:
    await add_ledger(sm, "0.6", provider="openai")
    await add_ledger(sm, "0.4", provider="anthropic")
    stub = StubLlmProvider(full_turn())

    items = await run(sm, stub, user_id)

    assert [type(i) for i in items] == [LimitReached]
    assert stub.calls == []


async def test_below_the_cap_the_call_is_made(sm: Sessionmaker, user_id: int) -> None:
    await add_ledger(sm, "0.99999999")
    stub = StubLlmProvider(full_turn())

    items = await run(sm, stub, user_id)

    assert isinstance(items[-1], LlmResult)
    assert len(stub.calls) == 1


async def test_yesterday_does_not_count(sm: Sessionmaker, user_id: int) -> None:
    await add_ledger(sm, "5", created_at_sql=f"{START_OF_DAY} - interval '1 second'")
    stub = StubLlmProvider(full_turn())

    items = await run(sm, stub, user_id)

    assert isinstance(items[-1], LlmResult)
    assert len(stub.calls) == 1


async def test_cap_from_env(sm: Sessionmaker, user_id: int) -> None:
    await add_ledger(sm, "0.5")
    stub = StubLlmProvider(full_turn())

    limited = await run(sm, stub, user_id, llm_env(**{CAP: "0.5"}))
    allowed = await run(sm, stub, user_id, llm_env(**{CAP: "2"}))

    assert [type(i) for i in limited] == [LimitReached]
    assert isinstance(allowed[-1], LlmResult)
    assert len(stub.calls) == 1


async def test_started_call_is_recorded(sm: Sessionmaker, user_id: int) -> None:
    """N2: a call started under the cap finishes and is recorded, even past the cap;
    the next call gets the limit text (overshoot ≤ one call)."""
    await add_ledger(sm, "0.999")
    # 1M input tokens at 0.92 EUR: the call alone costs more than the whole cap.
    stub = StubLlmProvider(full_turn(input_tokens=1_000_000, output_tokens=10))

    first = await run(sm, stub, user_id)
    second = await run(sm, stub, user_id)

    assert isinstance(first[-1], LlmResult)
    assert llm_rows(await ledger_rows(sm)) == expected_rows(user_id, 1_000_000, 10)
    assert [type(i) for i in second] == [LimitReached]
    assert len(stub.calls) == 1


# --- partial streams (N2, A5) ---------------------------------------------------------


async def test_partial_stream_error_after_a_report(
    sm: Sessionmaker, user_id: int
) -> None:
    failure = LlmError("anthropic APIConnectionError")
    stub = StubLlmProvider([usage(100, 1), delta("Bu"), usage(100, 40), failure])
    items: list[Any] = []

    with pytest.raises(LlmError) as raised:
        await run(sm, stub, user_id, items=items)

    assert raised.value is failure  # re-raised as it came
    assert [type(i) for i in items] == [TextDelta]
    # The last report wins.
    assert llm_rows(await ledger_rows(sm)) == expected_rows(user_id, 100, 40)


async def test_partial_stream_any_exception_is_recorded(
    sm: Sessionmaker, user_id: int
) -> None:
    stub = StubLlmProvider([usage(100, 1), RuntimeError("boom")])

    with pytest.raises(RuntimeError, match="boom"):
        await run(sm, stub, user_id)

    assert llm_rows(await ledger_rows(sm)) == expected_rows(user_id, 100, 1)


async def test_partial_stream_closed_early(sm: Sessionmaker, user_id: int) -> None:
    stub = StubLlmProvider(full_turn())

    async with aclosing(stream(sm, stub, user_id)) as metered:
        first = await anext(metered)

    assert isinstance(first, TextDelta)
    # The consumer stopped after the first delta: the last report is recorded.
    assert llm_rows(await ledger_rows(sm)) == expected_rows(user_id, INPUT_TOKENS, 1)


async def test_partial_stream_error_before_any_report(
    sm: Sessionmaker, user_id: int
) -> None:
    stub = StubLlmProvider([LlmError("anthropic RateLimitError (429)")])

    with pytest.raises(LlmError):
        await run(sm, stub, user_id)

    assert len(stub.calls) == 1
    assert await ledger_rows(sm) == []  # the call did not run


async def test_partial_stream_never_two_pairs(sm: Sessionmaker, user_id: int) -> None:
    stub = StubLlmProvider(
        [usage(100, 1), delta("Bu"), usage(100, 40), result(100, 41)]
    )

    async with aclosing(stream(sm, stub, user_id)) as metered:
        async for item in metered:
            if isinstance(item, LlmResult):
                break  # close right after the result

    assert llm_rows(await ledger_rows(sm)) == expected_rows(user_id, 100, 41)
