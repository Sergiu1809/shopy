"""One assistant turn (GH-21 B1, B2, B5, B8, N2, N6, N9, N11, N14, A2, A10–A14;
D-010, D-018, D-019, C-003, PATTERN-003, PATTERN-004, PATTERN-005).

`run_turn(session, utterance, turn_id=…, llm=…)` runs a bounded tool loop over the
metered LLM call and yields events: one `ToolRan` per tool as it finishes, then
either the approved `Speech` (and, for a guarded reply, `ShowProducts` and the
queued `ShowImages`) followed by `TurnEnd("completed")`, or `TurnEnd("limit")`, or
`TurnEnd("error")`. Nothing of the model's text is yielded before the guard passes.

GH-35: a successful `create_order_proposal` ends the turn at once with its summary
as `Speech(…, "proposal")` (verbatim, no guard), the queued `ShowImages`, then
`ProposalCreated`; a successful cart change adds `CartUpdated` right before
`TurnEnd`, whatever the ending. Cart and proposal results let the reply state their
`*_minor` amounts.

GH-36: the turn's utterance reaches the tools in `ToolContext.utterance`; a
successful `submit_confirmation_utterance` also ends the turn at once with its
fixed text as `Speech(…, "proposal")`, then `ProposalStatus` (none for a cancel).

Every call of a turn sends the same system prompt, tools and reply format; the turn
grows append-only, thinking blocks sent back unchanged (Haiku 5.5 rejects replayed
thinking after a change to `system`, `tools` or earlier messages). At most 6 tool
calls run; once they are spent the next call keeps the tools under
`tool_choice: none`. A rejected reply is regenerated once with English feedback;
a second rejection sends the safe reply. Caps per utterance and every write of
`conversations` and `messages` are the caller's.
"""

import asyncio
import dataclasses
import json
import logging
import time
from collections.abc import AsyncIterator, Iterable
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select

from app.agent.guard import (
    CatalogEntry,
    GuardFacts,
    Violation,
    check_reply,
    normalize,
)
from app.agent.llm import LlmError, LlmProvider, LlmResult
from app.agent.metered import LimitReached, LlmConfigError, metered_llm_stream
from app.agent.prompt import SYSTEM_PROMPT
from app.agent.reply import MAX_QUOTED_CHARS, REPLY_FORMAT, AgentReply, parse_reply
from app.agent.texts import LIMIT_REACHED, REFUSAL, SAFE_REPLY
from app.agent.tools import TOOLS, ToolContext, run_tool
from app.indexing.embeddings import EmbeddingError
from app.models import Product
from app.search import SearchConfigError
from app.usage.ledger import CostCapReached

logger = logging.getLogger("app.agent")

MAX_TOOL_CALLS = 6  # per turn, each tool_use block counts (C-003, B5)
MAX_FINAL_ATTEMPTS = 2  # the reply and one regeneration (N2)
NO_TOOLS = {"type": "none"}
TOOL_CALL_LIMIT = json.dumps(
    {
        "type": "tool_error",
        "code": "tool_call_limit",
        "message": "tool call limit reached; answer now",
    }
)
NOT_RUN = json.dumps(
    {
        "type": "tool_error",
        "code": "not_run",
        "message": "not run: the reply was rejected",
    }
)
_UNAVAILABLE = (LlmConfigError, LlmError, SearchConfigError, EmbeddingError)


# --- the session and the events (A12) -------------------------------------------------


@dataclass
class SessionKnowledge:
    """What this session's tool results showed (N6): product ids and texts, each
    normalized once when learnt (the guard searches them as stored)."""

    ids: set[int] = field(default_factory=set)
    texts: list[str] = field(default_factory=list)


@dataclass
class AgentSession:
    """One assistant session, in memory; a resumed one rebuilds `history` (D-026)."""

    user_id: int
    conversation_id: int | None  # None in the eval runner (logs only)
    tools: ToolContext  # user, store, sessionmaker, embeddings and env of the turn
    # Earlier turns: the user text and the text actually sent, nothing else (N6).
    history: list[dict[str, Any]] = field(default_factory=list)
    known: SessionKnowledge = field(default_factory=SessionKnowledge)


@dataclass(frozen=True)
class ToolRan:
    name: str
    input: Any
    result: str  # the content sent to the model
    is_error: bool


@dataclass(frozen=True)
class Speech:
    text: str
    kind: Literal["reply", "safe", "refusal", "proposal"]


@dataclass(frozen=True)
class ShowProducts:
    product_ids: list[int]


@dataclass(frozen=True)
class ShowImages:
    product_id: int


@dataclass(frozen=True)
class TurnEnd:
    status: Literal["completed", "limit", "error"]
    text: str | None = None  # LIMIT_REACHED for "limit"


@dataclass(frozen=True)
class CartUpdated:
    """The cart changed this turn (GH-35); the socket reads it when it sends."""


@dataclass(frozen=True)
class ProposalCreated:
    proposal_id: int


@dataclass(frozen=True)
class ProposalStatus:
    """An answer moved the proposal (GH-36): `event` is ambiguous,
    screen_fallback, confirmation_required, invalidated or expired; `detail`
    holds `ambiguous_count`, `expires_at` or `changes`."""

    proposal_id: int
    event: str
    detail: dict[str, Any] = field(default_factory=dict)


TurnEvent = (
    ToolRan
    | Speech
    | ShowProducts
    | ShowImages
    | CartUpdated
    | ProposalCreated
    | ProposalStatus
    | TurnEnd
)
# Tools that change the cart when they succeed (GH-35).
CART_WRITES = frozenset({"add_to_cart", "update_cart_item", "remove_from_cart"})
CONFIRMATION_TOOL = "submit_confirmation_utterance"
# Results whose every `*_minor` amount the reply may state (GH-35).
# GH-38: a new order or cancellation proposal ends the turn with its summary.
PROPOSAL_TOOLS = frozenset({"create_order_proposal", "create_cancellation_proposal"})
PRICED_SOURCES = frozenset({"cart", "order_proposal", "order"})  # GH-37: order


# --- what a tool result tells the guard (N3, N4, N6, A6) ------------------------------


def _values(node: Any, key: str) -> Iterable[int]:
    """Every integer under `key`, anywhere in a JSON value."""
    if isinstance(node, dict):
        for name, value in node.items():
            if name == key and isinstance(value, int) and not isinstance(value, bool):
                yield value
            else:
                yield from _values(value, key)
    elif isinstance(node, list):
        for value in node:
            yield from _values(value, key)


def _minor_values(node: Any) -> Iterable[int]:
    """Every integer under a key ending in `_minor`, anywhere in a JSON value."""
    if isinstance(node, dict):
        for name, value in node.items():
            if (
                name.endswith("_minor")
                and isinstance(value, int)
                and not isinstance(value, bool)
            ):
                yield value
            else:
                yield from _minor_values(value)
    elif isinstance(node, list):
        for value in node:
            yield from _minor_values(value)


def _product_ids(source: str, data: Any) -> list[int]:
    """The product ids a quoted-data result shows (not variant, review or image ids)."""
    if not isinstance(data, dict):
        return []
    if source in PRICED_SOURCES:  # a cart or a proposal: its lines' products
        lines = data.get("lines")
        rows = lines if isinstance(lines, list) else []
        ids = [ln.get("product_id") for ln in rows if isinstance(ln, dict)]
    elif source == "product":
        listed = data.get("products")
        products = listed if isinstance(listed, list) else [data]
        ids = [p.get("id") for p in products if isinstance(p, dict)]
    else:
        ids = [data.get("product_id")]
    return [i for i in ids if isinstance(i, int) and not isinstance(i, bool)]


@dataclass
class _TurnFacts:
    """Reset every turn: prices and stock count only when read this turn (§10.5)."""

    prices: set[int] = field(default_factory=set)
    stocks: set[int] = field(default_factory=set)
    texts: list[str] = field(default_factory=list)  # `normalize`d, as in knowledge


def _learn(content: str, known: SessionKnowledge, facts: _TurnFacts) -> None:
    envelope = json.loads(content)
    if not isinstance(envelope, dict) or envelope.get("type") != "quoted_data":
        return
    data = envelope.get("data")
    source = str(envelope.get("source"))
    known.ids.update(_product_ids(source, data))
    text = normalize(content)
    known.texts.append(text)
    facts.texts.append(text)
    facts.prices.update(_values(data, "price_minor"))
    if source in PRICED_SOURCES:  # line totals, subtotal, shipping, total (GH-35)
        facts.prices.update(_minor_values(data))
    facts.stocks.update(_values(data, "stock"))


# --- the turn -------------------------------------------------------------------------


def _cut(value: str) -> str:
    return value[:MAX_QUOTED_CHARS]


def _feedback(violations: list[Violation], tools_left: bool) -> str:
    listed = "; ".join(f"{v.kind}: {_cut(v.value)}" for v in violations)
    text = (
        f"Your reply was rejected by the output guard: {listed}. Write the reply"
        " again in the required JSON format, using only products, prices and stock"
        " from this turn's tool results."
    )
    if tools_left:
        text += " Call a tool if you need to check something."
    return text


async def _guard_facts(
    ctx: ToolContext, reply: AgentReply, known: SessionKnowledge, facts: _TurnFacts
) -> GuardFacts:
    """The store's catalog is read at every guard run (A15): never stale."""
    async with ctx.sessionmaker() as db:
        rows = (
            await db.execute(
                select(Product.id, Product.name, Product.brand).where(
                    Product.store_id == ctx.store_id
                )
            )
        ).all()
    catalog = [CatalogEntry(id=r.id, name=r.name, brand=r.brand) for r in rows]
    named = set(reply.product_refs)
    for ui in reply.ui:
        named.update(ui.product_ids)
    return GuardFacts(
        existing_ids=named & {entry.id for entry in catalog},
        known_ids=set(known.ids),
        session_text="\n".join(known.texts),
        turn_text="\n".join(facts.texts),
        catalog=catalog,
        prices=set(facts.prices),
        stocks=set(facts.stocks),
    )


def _log_latency(stage: str, started: float, turn_id: str) -> None:
    """Per-stage latency (brief §9.1, GH-51)."""
    ms = round((time.perf_counter() - started) * 1000)
    logger.info("latency stage=%s ms=%d turn_id=%s", stage, ms, turn_id)


async def _call(
    session: AgentSession,
    llm: LlmProvider,
    messages: list[dict[str, Any]],
    tool_choice: dict[str, Any] | None,
) -> LlmResult | LimitReached:
    """One metered LLM call, its text deltas dropped (nothing is shown before the
    guard, B1); closed with `aclosing`, so a cancel still writes its ledger rows."""
    ctx = session.tools
    result: LlmResult | LimitReached | None = None
    stream = metered_llm_stream(
        ctx.sessionmaker,
        provider=llm,
        user_id=ctx.user_id,
        system=SYSTEM_PROMPT,
        messages=messages,
        tools=TOOLS,
        output_format=REPLY_FORMAT,
        tool_choice=tool_choice,
        env=ctx.env,
    )
    async with aclosing(stream) as items:
        async for item in items:
            if isinstance(item, LlmResult | LimitReached):
                result = item
    if result is None:
        raise LlmError("the LLM stream ended without a result")
    return result


async def run_turn(
    session: AgentSession, utterance: str, *, turn_id: str, llm: LlmProvider
) -> AsyncIterator[TurnEvent]:
    """One turn: the events above. Errors end it as an outcome: a cap reached
    (`CostCapReached` from a tool, `LimitReached` from a call) → `TurnEnd("limit")`;
    the assistant unavailable (configuration, LLM, search or embedding error) →
    `TurnEnd("error")`, logged. Anything else propagates.

    History grows only when the turn completes (A13); knowledge grows as tools
    return, also in a turn that is later cancelled.
    """
    # The confirmation tool classifies this utterance, never a model argument.
    ctx = dataclasses.replace(session.tools, utterance=utterance)
    where = f"conversation_id={session.conversation_id} turn_id={turn_id}"
    # The utterance is only ever this user message, never in the system prompt (N14).
    messages: list[dict[str, Any]] = [
        *session.history,
        {"role": "user", "content": utterance},
    ]
    facts = _TurnFacts()
    images: list[int] = []
    calls_used = 0
    rejected: list[Violation] = []
    failed_attempts = 0
    cart_changed = False  # a cart tool succeeded this turn (GH-35)

    def finish(text: str) -> None:
        session.history.extend(
            [
                {"role": "user", "content": utterance},
                {"role": "assistant", "content": text},
            ]
        )

    try:
        while True:
            budget_left = calls_used < MAX_TOOL_CALLS
            started = time.perf_counter()
            result = await _call(
                session, llm, messages, None if budget_left else NO_TOOLS
            )
            _log_latency("llm", started, turn_id)
            if isinstance(result, LimitReached):
                if cart_changed:
                    yield CartUpdated()
                yield TurnEnd("limit", result.text)
                return
            # A refusal can cut a tool_use off: none of its tools run (B2, A10).
            if result.stop_reason == "refusal":
                finish(REFUSAL)
                yield Speech(REFUSAL, "refusal")
                if cart_changed:
                    yield CartUpdated()
                yield TurnEnd("completed")
                return

            if result.stop_reason == "tool_use" and result.tool_calls and budget_left:
                messages.append({"role": "assistant", "content": result.content})
                results: list[dict[str, Any]] = []
                for call in result.tool_calls:
                    block: dict[str, Any] = {
                        "type": "tool_result",
                        "tool_use_id": call.id,
                    }
                    if calls_used >= MAX_TOOL_CALLS:
                        results.append(
                            {**block, "content": TOOL_CALL_LIMIT, "is_error": True}
                        )
                        continue
                    ran = await run_tool(call.name, call.input, ctx)
                    calls_used += 1
                    block["content"] = ran.content
                    if ran.is_error:
                        block["is_error"] = True
                    else:
                        _learn(ran.content, session.known, facts)
                        if call.name == "show_images":
                            images.append(call.input["product_id"])
                        cart_changed = cart_changed or call.name in CART_WRITES
                    results.append(block)
                    yield ToolRan(call.name, call.input, ran.content, ran.is_error)
                    if call.name == CONFIRMATION_TOOL and not ran.is_error:
                        # The fixed text ends the turn (PATTERN-005, GH-36 A2).
                        answer = json.loads(ran.content)["data"]
                        finish(answer["speech"])
                        yield Speech(answer["speech"], "proposal")
                        for product_id in dict.fromkeys(images):
                            yield ShowImages(product_id)
                        if cart_changed:
                            yield CartUpdated()
                        if answer["event"] is not None:
                            detail = {
                                key: answer[key]
                                for key in ("ambiguous_count", "expires_at", "changes")
                                if key in answer
                            }
                            yield ProposalStatus(
                                answer["proposal_id"], answer["event"], detail
                            )
                        yield TurnEnd("completed")
                        return
                    if call.name in PROPOSAL_TOOLS and not ran.is_error:
                        # The summary ends the turn verbatim, never through the
                        # guard (brief §10.4 point 4, PATTERN-005); no more calls.
                        proposal = json.loads(ran.content)["data"]
                        finish(proposal["summary_text"])
                        yield Speech(proposal["summary_text"], "proposal")
                        for product_id in dict.fromkeys(images):
                            yield ShowImages(product_id)
                        if cart_changed:
                            yield CartUpdated()
                        yield ProposalCreated(proposal["id"])
                        yield TurnEnd("completed")
                        return
                messages.append({"role": "user", "content": results})
                continue

            # A final answer attempt.
            reply: AgentReply | None = None
            if result.stop_reason == "max_tokens":
                violations = [Violation("max_tokens", "the reply was cut off")]
            elif result.tool_calls:
                violations = [Violation("schema", "a tool call instead of the reply")]
            else:
                parsed = parse_reply(result.text)
                if isinstance(parsed, str):
                    violations = [Violation("schema", parsed)]
                elif parsed.refused:
                    finish(REFUSAL)
                    yield Speech(REFUSAL, "refusal")
                    if cart_changed:
                        yield CartUpdated()
                    yield TurnEnd("completed")
                    return
                else:
                    reply = parsed
                    guard = await _guard_facts(ctx, parsed, session.known, facts)
                    started = time.perf_counter()
                    violations = await asyncio.to_thread(check_reply, parsed, guard)
                    _log_latency("guard", started, turn_id)

            if reply is not None and not violations:
                finish(reply.speech)
                yield Speech(reply.speech, "reply")
                for ui in reply.ui:
                    yield ShowProducts(list(ui.product_ids))
                for product_id in dict.fromkeys(images):
                    yield ShowImages(product_id)
                if cart_changed:
                    yield CartUpdated()
                yield TurnEnd("completed")
                return

            for violation in violations:
                logger.warning(
                    "output guard violation %s kind=%s value=%s",
                    where,
                    violation.kind,
                    _cut(violation.value),
                )
            rejected.extend(violations)
            failed_attempts += 1
            if failed_attempts >= MAX_FINAL_ATTEMPTS:
                logger.error(
                    "safe reply sent %s kinds=%s values=%s",
                    where,
                    [v.kind for v in rejected],
                    [_cut(v.value) for v in rejected],
                )
                finish(SAFE_REPLY)
                yield Speech(SAFE_REPLY, "safe")
                if cart_changed:
                    yield CartUpdated()
                yield TurnEnd("completed")
                return
            # Regenerate (N2): the rejected content unchanged, then one user message
            # answering each of its tool_use blocks and naming the violations.
            if result.content:
                messages.append({"role": "assistant", "content": result.content})
            not_run: list[dict[str, Any]] = [
                {
                    "type": "tool_result",
                    "tool_use_id": call.id,
                    "content": NOT_RUN,
                    "is_error": True,
                }
                for call in result.tool_calls
            ]
            text = _feedback(violations, calls_used < MAX_TOOL_CALLS)
            messages.append(
                {"role": "user", "content": [*not_run, {"type": "text", "text": text}]}
            )
    except CostCapReached:
        if cart_changed:
            yield CartUpdated()
        yield TurnEnd("limit", LIMIT_REACHED)
    except _UNAVAILABLE as exc:
        logger.error(
            "assistant unavailable %s error=%s: %s", where, type(exc).__name__, exc
        )
        if cart_changed:
            yield CartUpdated()
        yield TurnEnd("error")
