"""The checkout tools inside a turn (GH-35; brief §10.4 point 4, §12.2; C-002, C-003,
D-010, PATTERN-004, PATTERN-005).

- A successful `create_order_proposal` ends the turn: no further LLM call; the
  proposal's `summary_text` is sent verbatim, never through the guard (like the
  refusal), then `CartUpdated` (when the cart changed this turn), `ProposalCreated`
  and `TurnEnd("completed")`.
- Every other reply still passes the guard: a cart or proposal amount (`*_minor`)
  read this turn may be stated; an invented total is rejected; the products of the
  cart lines count as seen.
- `CartUpdated` follows a successful cart change, after the reply's other events.

The LLM is the scripted stub; the tools run for real (`tool_data.make_catalog`).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from typing import Any, cast

import pytest

from app.agent import texts
from app.agent.orchestrator import (
    AgentSession,
    CartUpdated,
    ProposalCreated,
    ShowProducts,
    Speech,
    ToolRan,
    TurnEnd,
    run_turn,
)
from app.agent.tools import tool_context_for
from app.search import QueryEmbeddingCache
from tests.agent_data import final, tool_round
from tests.checkout_data import Buyer, Sessionmaker, make_buyer
from tests.indexing_data import rows
from tests.llm_data import LLM_ENV
from tests.stubs import StubEmbeddingProvider, StubLlmProvider
from tests.tool_data import Catalog, make_catalog, make_customer

TURN_ID = "7f8e9d6c-0000-4000-8000-000000000035"
SUMMARY_START = "Comanda ta: 1 bucată Lampă de birou (negru). Total: 169,99 lei."


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def catalog(sm: Sessionmaker) -> Catalog:
    return await make_catalog(sm)


@pytest.fixture
async def buyer(sm: Sessionmaker, catalog: Catalog) -> Buyer:
    return await make_buyer(sm, await make_customer(sm))


@pytest.fixture
async def session(sm: Sessionmaker, buyer: Buyer) -> AgentSession:
    ctx = await tool_context_for(
        sm,
        user_id=buyer.user_id,
        embedding_provider=StubEmbeddingProvider(),
        cache=QueryEmbeddingCache(),
        env=LLM_ENV,
        conversation_id=buyer.conversation_id,
    )
    return AgentSession(
        user_id=buyer.user_id, conversation_id=buyer.conversation_id, tools=ctx
    )


async def play(session: AgentSession, llm: StubLlmProvider, text: str) -> list[Any]:
    events: list[Any] = []
    turn = cast(
        AsyncGenerator[Any, None],
        run_turn(session, text, turn_id=TURN_ID, llm=llm),
    )
    async with aclosing(turn) as stream:
        async for event in stream:
            events.append(event)
    return events


def without_tools(events: Sequence[Any]) -> list[Any]:
    return [e for e in events if not isinstance(e, ToolRan)]


def propose_call(buyer: Buyer) -> tuple[str, dict[str, Any]]:
    return (
        "create_order_proposal",
        {"address_id": buyer.address_id, "payment_method_id": buyer.card_id},
    )


# --- the proposal ends the turn verbatim --------------------------------------------


async def test_proposal_summary_is_sent_verbatim(
    sm: Sessionmaker, session: AgentSession, catalog: Catalog, buyer: Buyer
) -> None:
    llm = StubLlmProvider(
        tool_round(("add_to_cart", {"variant_id": catalog.lamp_black, "quantity": 1})),
        tool_round(propose_call(buyer)),
        final("Nu ar trebui să ajungem aici."),
    )

    events = await play(session, llm, "Da, vreau lampa. Trimite-mi comanda.")

    [proposal] = await rows(sm, "SELECT id, summary_text FROM order_proposals")
    assert proposal.summary_text.startswith(SUMMARY_START)
    assert len(llm.calls) == 2  # no call after the proposal
    assert [r.name for r in events if isinstance(r, ToolRan)] == [
        "add_to_cart",
        "create_order_proposal",
    ]
    assert without_tools(events) == [
        Speech(proposal.summary_text, "proposal"),
        CartUpdated(),
        ProposalCreated(proposal.id),
        TurnEnd("completed"),
    ]
    assert session.history[-1] == {
        "role": "assistant",
        "content": proposal.summary_text,
    }


async def test_proposal_without_a_cart_change(
    sm: Sessionmaker, session: AgentSession, catalog: Catalog, buyer: Buyer
) -> None:
    """The cart was filled in an earlier turn: no `CartUpdated` now."""
    first = StubLlmProvider(
        tool_round(("add_to_cart", {"variant_id": catalog.lamp_black, "quantity": 1})),
        final("Am adăugat lampa în coș."),
    )
    await play(session, first, "Pune lampa în coș.")
    llm = StubLlmProvider(tool_round(propose_call(buyer)))

    events = await play(session, llm, "Fă comanda.")

    [proposal] = await rows(sm, "SELECT id, summary_text FROM order_proposals")
    assert without_tools(events) == [
        Speech(proposal.summary_text, "proposal"),
        ProposalCreated(proposal.id),
        TurnEnd("completed"),
    ]


async def test_failed_proposal_goes_back_to_the_model(
    session: AgentSession, buyer: Buyer
) -> None:
    """An empty cart: a tool error, and the turn goes on through the guard."""
    llm = StubLlmProvider(
        tool_round(propose_call(buyer)),
        final("Coșul tău este gol. Ce vrei să comanzi?"),
    )

    events = await play(session, llm, "Fă comanda.")

    [ran] = [e for e in events if isinstance(e, ToolRan)]
    assert ran.is_error
    assert without_tools(events) == [
        Speech("Coșul tău este gol. Ce vrei să comanzi?", "reply"),
        TurnEnd("completed"),
    ]
    assert len(llm.calls) == 2


# --- the guard still checks every other reply ---------------------------------------


async def test_cart_totals_may_be_stated(
    session: AgentSession, catalog: Catalog
) -> None:
    speech = (
        "Am pus lampa în coș. Subtotalul este 150,00 lei, livrarea 19,99 lei,"
        " totalul 169,99 lei."
    )
    llm = StubLlmProvider(
        tool_round(("add_to_cart", {"variant_id": catalog.lamp_black, "quantity": 1})),
        final(speech, [catalog.lamp]),
    )

    events = await play(session, llm, "Pune lampa în coș.")

    assert without_tools(events) == [
        Speech(speech, "reply"),
        CartUpdated(),
        TurnEnd("completed"),
    ]


async def test_view_cart_totals_and_products_count_as_seen(
    session: AgentSession, catalog: Catalog
) -> None:
    first = StubLlmProvider(
        tool_round(
            ("add_to_cart", {"variant_id": catalog.hoodie_s_black, "quantity": 2})
        ),
        final("Gata."),
    )
    await play(session, first, "Două hanorace S negre.")
    speech = "În coș ai Hanorac Nike, de 2 ori. Totalul este 499,98 lei."
    llm = StubLlmProvider(
        tool_round(("view_cart", {})),
        final(speech, [catalog.hoodie], [catalog.hoodie]),
    )

    events = await play(session, llm, "Ce am în coș?")

    # view_cart changes nothing: no CartUpdated.
    assert without_tools(events) == [
        Speech(speech, "reply"),
        ShowProducts([catalog.hoodie]),
        TurnEnd("completed"),
    ]


async def test_an_invented_total_is_rejected(
    session: AgentSession, catalog: Catalog
) -> None:
    invented = "Totalul coșului este 170,00 lei."
    llm = StubLlmProvider(
        tool_round(("add_to_cart", {"variant_id": catalog.lamp_black, "quantity": 1})),
        final(invented),
        final(invented),
    )

    events = await play(session, llm, "Pune lampa în coș.")

    assert without_tools(events) == [
        Speech(texts.SAFE_REPLY, "safe"),
        CartUpdated(),
        TurnEnd("completed"),
    ]


async def test_cart_amounts_from_an_earlier_turn_are_not_facts(
    session: AgentSession, catalog: Catalog
) -> None:
    """Amounts count only when read this turn (§10.5), cart totals too."""
    first = StubLlmProvider(
        tool_round(("add_to_cart", {"variant_id": catalog.lamp_black, "quantity": 1})),
        final("Totalul este 169,99 lei."),
    )
    await play(session, first, "Pune lampa în coș.")
    stale = "Totalul este tot 169,99 lei."
    llm = StubLlmProvider(final(stale), final(stale))

    events = await play(session, llm, "Cât am de plată?")

    assert without_tools(events) == [
        Speech(texts.SAFE_REPLY, "safe"),
        TurnEnd("completed"),
    ]


async def test_failed_cart_change_sends_no_update(
    session: AgentSession, catalog: Catalog
) -> None:
    llm = StubLlmProvider(
        tool_round(
            ("add_to_cart", {"variant_id": catalog.hoodie_m_black, "quantity": 1})
        ),
        final("Mărimea M neagră nu mai este pe stoc."),
    )

    events = await play(session, llm, "Vreau hanoracul M negru.")

    assert not any(isinstance(e, CartUpdated) for e in events)
