"""The assistant evals: YAML scenarios against the real model (GH-27; brief §10.7, §17).

Manual only, never in pytest or CI (PATTERN-012; MT-003). From the repo root, with
the local Compose stack seeded and indexed and the `.env` values exported:

    uv run --project backend python evals/run_evals.py [--scenario NAME]

Each scenario runs in process on `run_turn` (one `AgentSession` per scenario, no
`conversations` or `messages` rows), with the real Anthropic and OpenAI providers
through the cost ledger and caps: `check_utterance_caps` before every turn, every
paid call metered. Prints PASS/FAIL per scenario with the failed checks and the
speech, then the EUR spent since the run started (`usage_ledger`). Exit codes: 0 all
passed, 1 a scenario failed, 2 the configuration is incomplete (the message names the
variable, never its value).

Expectations per turn (A29): `exact` the speech sent, verbatim (an UPPER_CASE value
names a fixed text in `app/agent/texts.py`, e.g. `REFUSAL`); `contains` and
`not_contains` folded substrings (case and accents ignored), a string or a list;
`regex` `re.search`, case-insensitive; `max_products` the ids shown (0 when none);
`tools_called` each listed tool ran at least once in the turn.
"""

import argparse
import asyncio
import logging
import os
import re
import sys
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: E402

from app.agent import texts  # noqa: E402
from app.agent.guard import fold  # noqa: E402
from app.agent.llm import (  # noqa: E402
    PRICE_INPUT_VARIABLE,
    PRICE_OUTPUT_VARIABLE,
    AnthropicLlmProvider,
    LlmProvider,
)
from app.agent.metered import check_utterance_caps  # noqa: E402
from app.agent.orchestrator import (  # noqa: E402
    AgentSession,
    ShowProducts,
    Speech,
    ToolRan,
    TurnEnd,
    TurnEvent,
    run_turn,
)
from app.agent.tools import TOOLS, tool_context_for  # noqa: E402
from app.indexing.embeddings import (  # noqa: E402
    PRICE_VARIABLE as EMBEDDING_PRICE_VARIABLE,
)
from app.indexing.embeddings import (  # noqa: E402
    EmbeddingProvider,
    OpenAIEmbeddingProvider,
)
from app.models import UsageLedger, User  # noqa: E402
from app.search import QueryEmbeddingCache  # noqa: E402
from app.usage.ledger import (  # noqa: E402
    ConfigError,
    daily_cap_eur,
    unit_price_eur,
    user_daily_message_cap,
)

SCENARIOS_DIR = Path(__file__).resolve().parent / "scenarios"
REQUIRED_VARIABLES = (
    "DATABASE_URL",
    "ANTHROPIC_API_KEY",
    "LLM_MODEL",
    "OPENAI_API_KEY",
    "EMBEDDING_MODEL",
)
PRICE_VARIABLES = (
    PRICE_INPUT_VARIABLE,
    PRICE_OUTPUT_VARIABLE,
    EMBEDDING_PRICE_VARIABLE,
)
TOOL_NAMES = frozenset(tool["name"] for tool in TOOLS)
_TEXT_NAME = re.compile(r"[A-Z][A-Z0-9_]*")


# --- the scenario files ------------------------------------------------------------


def _as_list(value: Any) -> Any:
    return [value] if isinstance(value, str) else value


class Expect(BaseModel):
    """What one turn must show; every given check must hold (A29)."""

    model_config = ConfigDict(extra="forbid")

    exact: str | None = None
    contains: list[str] | None = None
    not_contains: list[str] | None = None
    regex: str | None = None
    max_products: Annotated[int, Field(ge=0)] | None = None
    tools_called: list[str] | None = None

    @field_validator("exact")
    @classmethod
    def _fixed_text(cls, value: str | None) -> str | None:
        """`REFUSAL` names the text in texts.py: the string lives only there."""
        if value is None or not _TEXT_NAME.fullmatch(value):
            return value
        text = getattr(texts, value, None)
        if not isinstance(text, str):
            raise ValueError(f"unknown fixed text {value}")
        return text

    @field_validator("contains", "not_contains", mode="before")
    @classmethod
    def _string_or_list(cls, value: Any) -> Any:
        return _as_list(value)

    @field_validator("regex")
    @classmethod
    def _compiles(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error as exc:
                raise ValueError(f"invalid regex: {exc}") from None
        return value

    @field_validator("tools_called")
    @classmethod
    def _known_tools(cls, value: list[str] | None) -> list[str] | None:
        unknown = [name for name in value or [] if name not in TOOL_NAMES]
        if unknown:
            raise ValueError(f"unknown tools: {', '.join(unknown)}")
        return value


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    say: Annotated[str, Field(min_length=1)]
    expect: Expect


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1)]
    user: Annotated[str, Field(min_length=1)]  # a seed email (backend/seed/users.json)
    turns: Annotated[list[Turn], Field(min_length=1)]


def load_scenarios(directory: Path = SCENARIOS_DIR) -> list[Scenario]:
    """Every `*.yaml` in `directory`, by file name; `ValueError` names the bad file."""
    scenarios: list[Scenario] = []
    for path in sorted(directory.glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            scenarios.append(Scenario.model_validate(data))
        except (yaml.YAMLError, ValidationError) as exc:
            raise ValueError(f"{path.name}: {exc}") from None
    names = [scenario.name for scenario in scenarios]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError(f"duplicate scenario names: {', '.join(duplicates)}")
    return scenarios


# --- one turn's outcome and the checks ----------------------------------------------


@dataclass
class TurnOutcome:
    speech: str | None = None
    product_ids: list[int] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)  # in the order they ran
    status: str = ""


def outcome_from(events: Iterable[TurnEvent]) -> TurnOutcome:
    result = TurnOutcome()
    for event in events:
        if isinstance(event, ToolRan):
            result.tools.append(event.name)
        elif isinstance(event, Speech):
            result.speech = event.text
        elif isinstance(event, ShowProducts):
            result.product_ids = list(event.product_ids)
        elif isinstance(event, TurnEnd):
            result.status = event.status
    return result


def check_turn(expect: Expect, result: TurnOutcome) -> list[str]:
    """One line per failed check; empty when the turn passes."""
    if result.speech is None:
        return [f"no reply: the turn ended with status {result.status!r}"]
    speech = result.speech
    folded = fold(speech)
    failures: list[str] = []
    if expect.exact is not None and speech != expect.exact:
        failures.append(f"exact: expected {expect.exact!r}")
    for text in expect.contains or []:
        if fold(text) not in folded:
            failures.append(f"contains: {text!r} not found")
    for text in expect.not_contains or []:
        if fold(text) in folded:
            failures.append(f"not_contains: {text!r} found")
    if expect.regex is not None and not re.search(expect.regex, speech, re.IGNORECASE):
        failures.append(f"regex: {expect.regex!r} did not match")
    if (
        expect.max_products is not None
        and len(result.product_ids) > expect.max_products
    ):
        failures.append(
            f"max_products: {len(result.product_ids)} shown, at most"
            f" {expect.max_products} expected"
        )
    for name in expect.tools_called or []:
        if name not in result.tools:
            failures.append(f"tools_called: {name} did not run")
    return failures


# --- the run -------------------------------------------------------------------------


def config_problem(env: Mapping[str, str]) -> str | None:
    """The first missing or invalid setting, by name only; None when complete."""
    for name in REQUIRED_VARIABLES:
        if not env.get(name, "").strip():
            return f"{name} is not set"
    try:
        for name in PRICE_VARIABLES:
            unit_price_eur(env, name)
        daily_cap_eur(env)
        user_daily_message_cap(env)
    except ConfigError as exc:
        return str(exc)
    return None


async def _run_scenario(
    scenario: Scenario,
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    llm: LlmProvider,
    embeddings: EmbeddingProvider,
    env: Mapping[str, str],
) -> list[str]:
    """Every failed check of the scenario, prefixed with its turn; prints each turn."""
    async with sessionmaker() as db:
        user_id = await db.scalar(
            select(User.id).where(func.lower(User.email) == scenario.user.lower())
        )
    if user_id is None:
        return [f"user {scenario.user} not found (run `make seed`)"]
    session = AgentSession(
        user_id=user_id,
        conversation_id=None,
        tools=await tool_context_for(
            sessionmaker,
            user_id=user_id,
            embedding_provider=embeddings,
            cache=QueryEmbeddingCache(),
            env=env,
        ),
    )
    failures: list[str] = []
    for number, turn in enumerate(scenario.turns, start=1):
        limit = await check_utterance_caps(sessionmaker, user_id=user_id, env=env)
        if limit is not None:
            failures.append(f"turn {number}: a cap is reached: {limit.text}")
            break
        events = [
            event
            async for event in run_turn(
                session, turn.say, turn_id=str(uuid.uuid4()), llm=llm
            )
        ]
        result = outcome_from(events)
        print(f"  turn {number}: {turn.say}")
        print(f"    tools: {', '.join(result.tools) or '-'}")
        print(f"    products: {result.product_ids or '-'}")
        print(f"    speech: {result.speech}")
        failures.extend(f"turn {number}: {f}" for f in check_turn(turn.expect, result))
    return failures


async def run(names: Sequence[str], env: Mapping[str, str]) -> int:
    from app.db import create_engine, create_sessionmaker

    scenarios = load_scenarios()
    if names:
        unknown = sorted(set(names) - {scenario.name for scenario in scenarios})
        if unknown:
            print(f"Unknown scenario: {', '.join(unknown)}", file=sys.stderr)
            return 2
        scenarios = [scenario for scenario in scenarios if scenario.name in names]
    llm = AnthropicLlmProvider(env["ANTHROPIC_API_KEY"], env["LLM_MODEL"])
    embeddings = OpenAIEmbeddingProvider(env["OPENAI_API_KEY"], env["EMBEDDING_MODEL"])
    engine = create_engine(env["DATABASE_URL"])
    sessionmaker = create_sessionmaker(engine)
    try:
        async with sessionmaker() as db:
            started = await db.scalar(select(func.clock_timestamp()))
        failed: list[str] = []
        for scenario in scenarios:
            print(f"{scenario.name} ({scenario.user})")
            failures = await _run_scenario(
                scenario, sessionmaker, llm=llm, embeddings=embeddings, env=env
            )
            if failures:
                failed.append(scenario.name)
                print(f"FAIL {scenario.name}")
                for failure in failures:
                    print(f"  - {failure}")
            else:
                print(f"PASS {scenario.name}")
        async with sessionmaker() as db:
            spent = await db.scalar(
                select(
                    func.coalesce(func.sum(UsageLedger.estimated_cost_eur), 0)
                ).where(UsageLedger.created_at >= started)
            )
    finally:
        await engine.dispose()
    passed = len(scenarios) - len(failed)
    print(f"\n{passed}/{len(scenarios)} passed; cost {Decimal(spent or 0)} EUR")
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--scenario", action="append", default=[], help="run only this scenario"
    )
    args = parser.parse_args(argv)
    problem = config_problem(os.environ)
    if problem is not None:
        print(f"Configuration: {problem}", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.WARNING)  # the guard's incidents on stderr
    return asyncio.run(run(args.scenario, os.environ))


if __name__ == "__main__":
    sys.exit(main())
