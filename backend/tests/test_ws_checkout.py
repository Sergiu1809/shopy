"""Cart and proposal events over the assistant socket (GH-35; C-002, D-010,
PATTERN-004, PATTERN-005).

A turn that changed the cart sends `ui.cart_updated {cart}` (read from the database
when sent) after the reply and its `ui.show_*` events; a turn that created a
proposal sends the summary as `agent.text.delta`, then `ui.cart_updated` (when the
cart changed), then `proposal.created {proposal}` (read from the database, never the
hash), then `agent.turn.done`.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi import FastAPI

from app.api.assistant import get_assistant_runtime
from tests.agent_data import final, tool_round
from tests.checkout_data import Sessionmaker, add_address, add_card
from tests.indexing_data import rows
from tests.stubs import StubEmbeddingProvider, StubLlmProvider
from tests.tool_data import Catalog, make_catalog, make_customer
from tests.ws import TURN_ID, TURN_ID_2, WsClient, make_runtime, open_session, utterance


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def catalog(sm: Sessionmaker) -> Catalog:
    return await make_catalog(sm)


@pytest.fixture
async def customer(sm: Sessionmaker, catalog: Catalog) -> dict[str, int]:
    user = await make_customer(sm)
    return {
        "user": user,
        "address": await add_address(sm, user),
        "card": await add_card(sm, user),
    }


@pytest.fixture
def base_app() -> FastAPI:
    from app.main import app

    return app


@pytest.fixture
async def clients() -> AsyncIterator[list[WsClient]]:
    opened: list[WsClient] = []
    yield opened
    for client in opened:
        await client.stop()


@pytest.fixture
def serve(
    base_app: FastAPI,
    sm: Sessionmaker,
    customer: dict[str, int],
    clients: list[WsClient],
) -> Iterator[Any]:
    async def make(llm: Any) -> WsClient:
        runtime = make_runtime(sm, llm, StubEmbeddingProvider())
        base_app.dependency_overrides[get_assistant_runtime] = lambda: runtime
        client = await open_session(base_app, customer["user"])
        clients.append(client)
        return client

    try:
        yield make
    finally:
        base_app.dependency_overrides.pop(get_assistant_runtime, None)


def lamp_line(c: Catalog, quantity: int) -> dict[str, Any]:
    return {
        "variant_id": c.lamp_black,
        "product_id": c.lamp,
        "name": "Lampă de birou",
        "brand": "Philips",
        "attributes": {"color": "negru"},
        "quantity": quantity,
        "unit_price_minor": 15000,
        "line_total_minor": 15000 * quantity,
    }


async def test_cart_change_sends_cart_updated(serve: Any, catalog: Catalog) -> None:
    speech = "Am pus lampa în coș."
    llm = StubLlmProvider(
        tool_round(("add_to_cart", {"variant_id": catalog.lamp_black, "quantity": 1})),
        final(speech, [catalog.lamp], [catalog.lamp]),
    )
    client = await serve(llm)

    await client.send_json(utterance("Pune lampa în coș."))
    events = await client.receive_until("agent.turn.done")

    assert [e["type"] for e in events] == [
        "agent.text.delta",
        "ui.show_products",
        "ui.cart_updated",
        "agent.turn.done",
    ]
    assert events[2] == {
        "type": "ui.cart_updated",
        "v": 1,
        "turn_id": TURN_ID,
        "cart": {
            "lines": [lamp_line(catalog, 1)],
            "subtotal_minor": 15000,
            "shipping_minor": 1999,
            "total_minor": 16999,
        },
    }
    await client.expect_silence()


async def test_proposal_events(
    serve: Any, sm: Sessionmaker, catalog: Catalog, customer: dict[str, int]
) -> None:
    llm = StubLlmProvider(
        tool_round(("add_to_cart", {"variant_id": catalog.lamp_black, "quantity": 1})),
        tool_round(
            (
                "create_order_proposal",
                {
                    "address_id": customer["address"],
                    "payment_method_id": customer["card"],
                },
            )
        ),
    )
    client = await serve(llm)

    await client.send_json(utterance("Comandă lampa."))
    events = await client.receive_until("agent.turn.done")

    [row] = await rows(
        sm,
        "SELECT id, summary_text, proposal_hash,"
        " to_char(expires_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')"
        " AS expires FROM order_proposals",
    )
    assert [e["type"] for e in events] == [
        "agent.text.delta",
        "ui.cart_updated",
        "proposal.created",
        "agent.turn.done",
    ]
    assert events[0]["text"] == row.summary_text
    assert events[2] == {
        "type": "proposal.created",
        "v": 1,
        "turn_id": TURN_ID,
        "proposal": {
            "id": row.id,
            "status": "PROPOSED",
            "lines": [lamp_line(catalog, 1)],
            "subtotal_minor": 15000,
            "shipping_minor": 1999,
            "total_minor": 16999,
            "address": {
                "label": "Acasă",
                "full_name": "Ana Popescu",
                "phone": "+40712345678",
                "street": "Str. Lalelelor 5",
                "city": "Cluj-Napoca",
                "county": "Cluj",
                "postal_code": "400001",
            },
            "payment_method": {
                "id": customer["card"],
                "brand": "visa",
                "last4": "4242",
            },
            "summary_text": row.summary_text,
            "expires_at": row.expires,
        },
    }
    assert row.proposal_hash not in json.dumps(events)
    assert events[3]["status"] == "completed"
    await client.expect_silence()
    stored = await rows(
        sm, "SELECT role, content FROM messages WHERE role = 'assistant'"
    )
    assert [r.content for r in stored] == [row.summary_text]


# --- GH-36: the answer to an open proposal (C-002) ---------------------------------

TURN_ID_3 = "2d8c5e3a-4b6f-4c7d-8e9f-1a2b3c4d5e6f"


def answer() -> list[Any]:
    return tool_round(("submit_confirmation_utterance", {"proposal_id": 1}))


async def test_confirmation_events(
    serve: Any, sm: Sessionmaker, catalog: Catalog, customer: dict[str, int]
) -> None:
    llm = StubLlmProvider(
        tool_round(("add_to_cart", {"variant_id": catalog.lamp_black, "quantity": 1})),
        tool_round(
            (
                "create_order_proposal",
                {
                    "address_id": customer["address"],
                    "payment_method_id": customer["card"],
                },
            )
        ),
        answer(),
        answer(),
        final("Comanda a fost plasată."),  # never played: the tool ends the turn
    )
    client = await serve(llm)
    await client.send_json(utterance("Comandă lampa."))
    created = await client.receive_until("agent.turn.done")
    assert created[-2]["proposal"]["id"] == 1  # the script names proposal 1

    await client.send_json(utterance("poate", TURN_ID_2))
    events = await client.receive_until("agent.turn.done")

    [row] = await rows(
        sm,
        "SELECT summary_text, to_char(expires_at AT TIME ZONE 'UTC',"
        ' \'YYYY-MM-DD"T"HH24:MI:SS"Z"\') AS expires FROM order_proposals',
    )
    assert [e["type"] for e in events] == [
        "agent.text.delta",
        "proposal.ambiguous",
        "agent.turn.done",
    ]
    assert events[0]["text"] == "Nu am înțeles clar. " + row.summary_text
    assert events[1] == {
        "type": "proposal.ambiguous",
        "v": 1,
        "turn_id": TURN_ID_2,
        "proposal_id": 1,
        "ambiguous_count": 1,
    }

    await client.send_json(utterance("Da, plasează comanda.", TURN_ID_3))
    events = await client.receive_until("agent.turn.done")

    assert [e["type"] for e in events] == [
        "agent.text.delta",
        "confirmation.required",
        "agent.turn.done",
    ]
    assert events[0]["text"] == "Confirmă cu Face ID pe ecran."
    assert events[1] == {
        "type": "confirmation.required",
        "v": 1,
        "turn_id": TURN_ID_3,
        "proposal_id": 1,
        "expires_at": row.expires,
    }
    assert events[2]["status"] == "completed"
    await client.expect_silence()
    stored = await rows(
        sm, "SELECT content FROM messages WHERE role = 'assistant' ORDER BY id"
    )
    assert [r.content for r in stored][1:] == [
        "Nu am înțeles clar. " + row.summary_text,
        "Confirmă cu Face ID pe ecran.",
    ]
