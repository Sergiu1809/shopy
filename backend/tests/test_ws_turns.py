"""Turns over the assistant socket (GH-26 B1, B6, B7, B8, N7, N9, N10, A19–A22;
D-010, D-019, D-020, C-002, PATTERN-004, PATTERN-005, PATTERN-011).

A turn: `check_utterance_caps` once; the `user` row (always); at a cap the limit
text (`assistant` row, `limit.reached`, done `limit`) and no paid call; otherwise
`run_turn` with a `tool` row per call that ran, the `assistant` row with the text
sent, then `agent.text.delta` (the whole speech), `ui.show_products` (card data read
fresh from the database), `ui.show_images` (no URL), `agent.turn.done`. Cancel
stops the turn: user and tool rows stay, no assistant row, ledger rows written.

The LLM and embeddings are stubs (PATTERN-012); the tools run for real on a committed
database per test (`tool_data.make_catalog`: hoodie Nike 24999/24999/26999 with stock
5/0/3, tee Adidas 9999/4, lamp Philips 15000/2).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent import texts
from app.agent.llm import LlmError, UsageReport
from app.api.assistant import get_assistant_runtime
from tests.agent_data import HANG, HangingLlm, final, tool_round
from tests.indexing_data import add_ledger, execute, ledger_rows, rows
from tests.llm_data import add_messages, make_conversation
from tests.stubs import StubEmbeddingProvider, StubLlmProvider
from tests.tool_data import QUERY, Catalog, add_image, make_catalog, make_customer
from tests.ws import (
    TURN_ID,
    TURN_ID_2,
    WsClient,
    cancel,
    eventually,
    make_runtime,
    open_session,
    utterance,
)

Sessionmaker = async_sessionmaker[AsyncSession]
UTTERANCE = "Vreau un hanorac negru."
PRICE_SPEECH = "Hanoracul Nike costă 249,99 lei."
# 2,000,000 input tokens × 0.92 EUR / 1M = 1.84 EUR ≥ the 1 EUR cap (LLM_ENV).
OVER_CAP_TOKENS = 2_000_000


@pytest.fixture
async def sm(indexing_sessionmaker: Sessionmaker) -> Sessionmaker:
    return indexing_sessionmaker


@pytest.fixture
async def catalog(sm: Sessionmaker) -> Catalog:
    return await make_catalog(sm)


@pytest.fixture
async def customer(sm: Sessionmaker, catalog: Catalog) -> int:
    return await make_customer(sm)


@pytest.fixture
def embeddings() -> StubEmbeddingProvider:
    return StubEmbeddingProvider()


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
    embeddings: StubEmbeddingProvider,
    customer: int,
    clients: list[WsClient],
) -> Iterator[Any]:
    """`await serve(llm)` → a socket with a started session on that LLM."""

    async def make(llm: Any, *, no_embeddings: bool = False) -> WsClient:
        provider = None if no_embeddings else embeddings
        runtime = make_runtime(sm, llm, provider)
        base_app.dependency_overrides[get_assistant_runtime] = lambda: runtime
        client = await open_session(base_app, customer)
        clients.append(client)
        return client

    try:
        yield make
    finally:
        base_app.dependency_overrides.pop(get_assistant_runtime, None)


async def messages(sm: Sessionmaker) -> list[Any]:
    return await rows(
        sm,
        "SELECT m.role, m.content, m.tool_name, c.user_id FROM messages m"
        " JOIN conversations c ON c.id = m.conversation_id ORDER BY m.id",
    )


async def conversation(sm: Sessionmaker) -> Any:
    [row] = await rows(
        sm, "SELECT id, user_id, channel, started_at, ended_at FROM conversations"
    )
    return row


def types(events: Sequence[dict[str, Any]]) -> list[str]:
    return [e["type"] for e in events]


def card(
    product_id: int,
    name: str,
    brand: str,
    rating_avg: str | None,
    rating_count: int,
    variants: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "id": product_id,
        "name": name,
        "brand": brand,
        "rating_avg": rating_avg,
        "rating_count": rating_count,
        "variants": variants,
    }


def hoodie_card(c: Catalog, s_black_price: int = 24999) -> dict[str, Any]:
    return card(
        c.hoodie,
        "Hanorac Nike",
        "Nike",
        "4.30",
        12,
        [
            {
                "id": c.hoodie_s_black,
                "attributes": {"size": "S", "color": "negru"},
                "price_minor": s_black_price,
                "stock": 5,
            },
            {
                "id": c.hoodie_m_black,
                "attributes": {"size": "M", "color": "negru"},
                "price_minor": 24999,
                "stock": 0,
            },
            {
                "id": c.hoodie_m_white,
                "attributes": {"size": "M", "color": "alb"},
                "price_minor": 26999,
                "stock": 3,
            },
        ],
    )


# --- event order and card data (B1, B6, B7, B8) ---------------------------------------


async def test_event_order(serve: Any, sm: Sessionmaker, catalog: Catalog) -> None:
    image_2 = await add_image(sm, catalog.hoodie, 2, alt_text="Spate")
    image_1 = await add_image(sm, catalog.hoodie, 1, alt_text="Față")
    llm = StubLlmProvider(
        tool_round(
            ("get_product", {"product_id": catalog.hoodie}),
            ("show_images", {"product_id": catalog.hoodie}),
        ),
        final(PRICE_SPEECH, [catalog.hoodie], [catalog.hoodie]),
    )
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    events = await client.receive_until("agent.turn.done")

    assert events == [
        {"type": "agent.text.delta", "v": 1, "turn_id": TURN_ID, "text": PRICE_SPEECH},
        {
            "type": "ui.show_products",
            "v": 1,
            "turn_id": TURN_ID,
            "products": [hoodie_card(catalog)],
        },
        {
            "type": "ui.show_images",
            "v": 1,
            "turn_id": TURN_ID,
            "product_id": catalog.hoodie,
            "images": [
                {"id": image_1, "alt_text": "Față", "position": 1},
                {"id": image_2, "alt_text": "Spate", "position": 2},
            ],
        },
        {"type": "agent.turn.done", "v": 1, "turn_id": TURN_ID, "status": "completed"},
    ]
    await client.expect_silence()


async def test_cards_in_ui_order(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    """Cards follow the reply's `ui` order, variants by id, no rating as null."""
    llm = StubLlmProvider(
        tool_round(
            ("get_product", {"product_id": catalog.lamp}),
            ("get_product", {"product_id": catalog.tee}),
        ),
        final(
            "Iată lampa și tricoul.",
            [catalog.lamp, catalog.tee],
            [
                catalog.lamp,
                catalog.tee,
            ],
        ),
    )
    client = await serve(llm)

    await client.send_json(utterance("Ce mai aveți?"))
    events = await client.receive_until("agent.turn.done")

    [products] = [e for e in events if e["type"] == "ui.show_products"]
    assert [p["id"] for p in products["products"]] == [catalog.lamp, catalog.tee]
    lamp = products["products"][0]
    assert lamp["rating_avg"] is None
    assert lamp["variants"] == [
        {
            "id": catalog.lamp_black,
            "attributes": {"color": "negru"},
            "price_minor": 15000,
            "stock": 2,
        }
    ]


class PriceChangingLlm(StubLlmProvider):
    """Before its second call (the final answer), an admin changes a price."""

    def __init__(self, sm: Sessionmaker, variant_id: int, *turns: Any) -> None:
        super().__init__(*turns)
        self.sm = sm
        self.variant_id = variant_id

    async def _play(self, turn: Sequence[Any]) -> Any:
        if len(self.calls) == 2:
            await execute(
                self.sm,
                "UPDATE product_variants SET price_minor = 19999 WHERE id = :id",
                id=self.variant_id,
            )
        async for item in super()._play(turn):
            yield item


async def test_cards_read_fresh(serve: Any, sm: Sessionmaker, catalog: Catalog) -> None:
    """The speech was guarded against the price the tool read; the card shows the
    price in the database when the card is sent (D-010)."""
    llm = PriceChangingLlm(
        sm,
        catalog.hoodie_s_black,
        tool_round(("get_product", {"product_id": catalog.hoodie})),
        final(PRICE_SPEECH, [catalog.hoodie], [catalog.hoodie]),
    )
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    events = await client.receive_until("agent.turn.done")

    assert events[0]["text"] == PRICE_SPEECH
    assert events[1]["products"] == [hoodie_card(catalog, s_black_price=19999)]


async def test_deleted_products_are_skipped(
    serve: Any, sm: Sessionmaker, catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A product deleted between the guard and the card read has no card."""
    from app.api import assistant
    from app.api.products import product_cards as real_cards

    async def cards_after_delete(db: Any, store_id: int, ids: Any) -> Any:
        await execute(sm, "DELETE FROM products WHERE id = :id", id=catalog.tee)
        return await real_cards(db, store_id, ids)

    monkeypatch.setattr(assistant, "product_cards", cards_after_delete)
    llm = StubLlmProvider(
        tool_round(
            ("get_product", {"product_id": catalog.lamp}),
            ("get_product", {"product_id": catalog.tee}),
        ),
        final(
            "Iată lampa și tricoul.",
            [catalog.lamp, catalog.tee],
            [catalog.tee, catalog.lamp],
        ),
    )
    client = await serve(llm)

    await client.send_json(utterance("Ce mai aveți?"))
    events = await client.receive_until("agent.turn.done")

    assert types(events) == ["agent.text.delta", "ui.show_products", "agent.turn.done"]
    assert [p["id"] for p in events[1]["products"]] == [catalog.lamp]


async def test_no_products_event_when_every_card_is_gone(
    serve: Any, sm: Sessionmaker, catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A product deleted between the guard and the card read: no empty event."""
    from app.api import assistant
    from app.api.products import product_cards as real_cards

    async def cards_after_delete(db: Any, store_id: int, ids: Any) -> Any:
        await execute(sm, "DELETE FROM products WHERE id = :id", id=catalog.lamp)
        return await real_cards(db, store_id, ids)

    monkeypatch.setattr(assistant, "product_cards", cards_after_delete)
    llm = StubLlmProvider(
        tool_round(("get_product", {"product_id": catalog.lamp})),
        final("Iată lampa.", [catalog.lamp], [catalog.lamp]),
    )
    client = await serve(llm)

    await client.send_json(utterance("O lampă"))
    events = await client.receive_until("agent.turn.done")

    assert types(events) == ["agent.text.delta", "agent.turn.done"]


async def test_images_without_url(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    await add_image(sm, catalog.lamp, 1, storage_key="products/secret-key.jpg")
    llm = StubLlmProvider(
        tool_round(
            ("get_product", {"product_id": catalog.lamp}),
            ("show_images", {"product_id": catalog.lamp}),
            ("show_images", {"product_id": catalog.tee}),
        ),
        final("Iată lampa.", [catalog.lamp], [catalog.lamp]),
    )
    client = await serve(llm)

    await client.send_json(utterance("O lampă"))
    events = await client.receive_until("agent.turn.done")

    images = [e for e in events if e["type"] == "ui.show_images"]
    assert [e["product_id"] for e in images] == [catalog.lamp, catalog.tee]
    assert images[1]["images"] == []
    assert "secret-key" not in json.dumps(events)
    assert all(set(i) == {"id", "alt_text", "position"} for i in images[0]["images"])


# --- persistence (N10; D-020) ---------------------------------------------------------


async def test_persistence_of_a_completed_turn(
    serve: Any, sm: Sessionmaker, catalog: Catalog, customer: int
) -> None:
    llm = StubLlmProvider(
        tool_round(
            ("get_product", {"product_id": catalog.hoodie}),
            ("get_product", {"product_id": 987_654_321}),
        ),
        final(PRICE_SPEECH, [catalog.hoodie], [catalog.hoodie]),
    )
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    await client.receive_until("agent.turn.done")

    stored = await messages(sm)
    assert [(m.role, m.tool_name) for m in stored] == [
        ("user", None),
        ("tool", "get_product"),
        ("tool", "get_product"),
        ("assistant", None),
    ]
    assert all(m.user_id == customer for m in stored)
    assert stored[0].content == UTTERANCE
    assert stored[3].content == PRICE_SPEECH
    first = json.loads(stored[1].content)
    assert set(first) == {"input", "result"}
    assert first["input"] == {"product_id": catalog.hoodie}
    assert first["result"]["type"] == "quoted_data"
    assert first["result"]["data"]["id"] == catalog.hoodie
    # The result as it was sent to the model, parsed.
    sent = llm.calls[1].messages[2]["content"][0]["content"]
    assert first["result"] == json.loads(sent)
    second = json.loads(stored[2].content)
    assert second["input"] == {"product_id": 987_654_321}
    assert second["result"]["type"] == "tool_error"


async def test_persistence_of_the_safe_reply(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    """Rejected drafts are never stored; the text sent is."""
    llm = StubLlmProvider(
        tool_round(("get_product", {"product_id": catalog.hoodie})),
        final("Costă 199,99 lei.", [catalog.hoodie], [catalog.hoodie]),
    )
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    events = await client.receive_until("agent.turn.done")

    assert types(events) == ["agent.text.delta", "agent.turn.done"]
    assert events[0]["text"] == texts.SAFE_REPLY
    stored = await messages(sm)
    assert [m.role for m in stored] == ["user", "tool", "assistant"]
    assert stored[-1].content == texts.SAFE_REPLY
    assert not any("199,99" in m.content for m in stored)


async def test_persistence_of_a_refusal(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    llm = StubLlmProvider(final("Iată o rețetă.", refused=True))
    client = await serve(llm)

    await client.send_json(utterance("Dă-mi o rețetă de clătite."))
    events = await client.receive_until("agent.turn.done")

    assert types(events) == ["agent.text.delta", "agent.turn.done"]
    assert events[0]["text"] == texts.REFUSAL
    assert events[1]["status"] == "completed"
    stored = await messages(sm)
    assert [(m.role, m.content) for m in stored] == [
        ("user", "Dă-mi o rețetă de clătite."),
        ("assistant", texts.REFUSAL),
    ]


async def test_unavailable_stores_no_assistant_row(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    llm = StubLlmProvider(
        tool_round(("get_product", {"product_id": catalog.hoodie})),
        [UsageReport(input_tokens=10, output_tokens=1), LlmError("boom")],
    )
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    events = await client.receive_until("agent.turn.done")

    assert events == [
        {
            "type": "error",
            "v": 1,
            "turn_id": TURN_ID,
            "code": "assistant_unavailable",
            "message": events[0]["message"],
        },
        {"type": "agent.turn.done", "v": 1, "turn_id": TURN_ID, "status": "error"},
    ]
    assert events[0]["message"].isascii()
    assert "boom" not in events[0]["message"]
    assert [m.role for m in await messages(sm)] == ["user", "tool"]


@pytest.mark.parametrize("missing", ["llm", "embeddings"])
async def test_no_provider_configured(
    serve: Any,
    sm: Sessionmaker,
    catalog: Catalog,
    embeddings: StubEmbeddingProvider,
    missing: str,
) -> None:
    llm = StubLlmProvider(final("Salut!"))
    if missing == "llm":
        client = await serve(None)
    else:
        client = await serve(llm, no_embeddings=True)

    await client.send_json(utterance(UTTERANCE))
    events = await client.receive_until("agent.turn.done")

    assert types(events) == ["error", "agent.turn.done"]
    assert events[0]["code"] == "assistant_unavailable"
    assert events[1]["status"] == "error"
    assert llm.calls == []
    assert embeddings.calls == []
    assert [m.role for m in await messages(sm)] == ["user"]


async def test_turns_in_one_session_share_the_context(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    """One `AgentSession` per socket (N6): turn 2's call carries turn 1's text."""
    llm = StubLlmProvider(final("Salut!"))
    client = await serve(llm)

    await client.send_json(utterance("Bună", TURN_ID))
    await client.receive_until("agent.turn.done")
    await client.send_json(utterance("Ce faci?", TURN_ID_2))
    await client.receive_until("agent.turn.done")

    assert llm.calls[1].messages == [
        {"role": "user", "content": "Bună"},
        {"role": "assistant", "content": "Salut!"},
        {"role": "user", "content": "Ce faci?"},
    ]


# --- limits (D-019; test 22 end to end) -----------------------------------------------


async def assert_limit_turn(
    client: WsClient, sm: Sessionmaker, llm: StubLlmProvider, embeddings: Any
) -> None:
    await client.send_json(utterance(UTTERANCE))
    events = await client.receive_until("agent.turn.done")

    assert events == [
        {
            "type": "limit.reached",
            "v": 1,
            "turn_id": TURN_ID,
            "text": texts.LIMIT_REACHED,
        },
        {"type": "agent.turn.done", "v": 1, "turn_id": TURN_ID, "status": "limit"},
    ]
    assert llm.calls == []
    assert embeddings.calls == []


async def test_22_user_cap(
    serve: Any,
    sm: Sessionmaker,
    customer: int,
    embeddings: StubEmbeddingProvider,
) -> None:
    earlier = await make_conversation(sm, customer)
    await add_messages(sm, earlier, 100)
    llm = StubLlmProvider(final("Salut!"))
    client = await serve(llm)

    await assert_limit_turn(client, sm, llm, embeddings)

    current = await conversation_rows(sm, exclude=earlier)
    assert [(m.role, m.content) for m in current] == [
        ("user", UTTERANCE),
        ("assistant", texts.LIMIT_REACHED),
    ]


async def test_22_global_cap(
    serve: Any, sm: Sessionmaker, embeddings: StubEmbeddingProvider
) -> None:
    await add_ledger(sm, "1.00")
    llm = StubLlmProvider(final("Salut!"))
    client = await serve(llm)

    await assert_limit_turn(client, sm, llm, embeddings)

    assert [(m.role, m.content) for m in await messages(sm)] == [
        ("user", UTTERANCE),
        ("assistant", texts.LIMIT_REACHED),
    ]


async def test_22_the_100th_passes(serve: Any, sm: Sessionmaker, customer: int) -> None:
    earlier = await make_conversation(sm, customer)
    await add_messages(sm, earlier, 99)
    llm = StubLlmProvider(final("Salut!"))
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    events = await client.receive_until("agent.turn.done")

    assert events[-1]["status"] == "completed"
    assert len(llm.calls) == 1


async def conversation_rows(sm: Sessionmaker, *, exclude: int) -> list[Any]:
    return await rows(
        sm,
        "SELECT role, content FROM messages WHERE conversation_id <> :exclude"
        " ORDER BY id",
        exclude=exclude,
    )


async def test_limit_mid_turn(serve: Any, sm: Sessionmaker, catalog: Catalog) -> None:
    llm = StubLlmProvider(
        tool_round(
            ("get_product", {"product_id": catalog.hoodie}),
            input_tokens=OVER_CAP_TOKENS,
        ),
        final("Salut!"),
    )
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    events = await client.receive_until("agent.turn.done")

    assert types(events) == ["limit.reached", "agent.turn.done"]
    assert events[0]["text"] == texts.LIMIT_REACHED
    assert events[1]["status"] == "limit"
    assert len(llm.calls) == 1
    assert [(m.role, m.content) for m in await messages(sm) if m.role != "tool"] == [
        ("user", UTTERANCE),
        ("assistant", texts.LIMIT_REACHED),
    ]


async def test_cost_cap_from_a_tool(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    llm = StubLlmProvider(
        tool_round(("search_products", {"query": QUERY}), input_tokens=OVER_CAP_TOKENS),
        final("Salut!"),
    )
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    events = await client.receive_until("agent.turn.done")

    assert types(events) == ["limit.reached", "agent.turn.done"]
    assert [m.role for m in await messages(sm)] == ["user", "assistant"]


# --- cancel (N8) ----------------------------------------------------------------------


async def test_cancel_a_running_turn(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    llm = HangingLlm(
        tool_round(("get_product", {"product_id": catalog.hoodie})),
        [UsageReport(input_tokens=500, output_tokens=7), HANG],
        final("Salut!"),
    )
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    await asyncio.wait_for(llm.hanging.wait(), timeout=10)
    await client.send_json(cancel(TURN_ID))
    events = await client.receive_until("agent.turn.done")

    assert events == [
        {"type": "agent.turn.done", "v": 1, "turn_id": TURN_ID, "status": "cancelled"}
    ]
    assert llm.unfinished == 1
    assert [(m.role, m.tool_name) for m in await messages(sm)] == [
        ("user", None),
        ("tool", "get_product"),
    ]
    llm_units = sorted(
        (r.operation, r.units)
        for r in await ledger_rows(sm)
        if r.operation.startswith("llm_")
    )
    assert llm_units == [
        ("llm_input", 100),
        ("llm_input", 500),
        ("llm_output", 7),
        ("llm_output", 20),
    ]

    # The next utterance is accepted, and the cancelled turn left no history.
    await client.send_json(utterance("Bună", TURN_ID_2))
    events = await client.receive_until("agent.turn.done")
    assert events[-1] == {
        "type": "agent.turn.done",
        "v": 1,
        "turn_id": TURN_ID_2,
        "status": "completed",
    }
    assert llm.calls[-1].messages == [{"role": "user", "content": "Bună"}]


async def test_cancel_for_another_turn_id_is_ignored(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    gate = asyncio.Event()
    llm = StubLlmProvider(final("Salut!"), gate=gate)
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE, TURN_ID))
    await client.send_json(cancel(TURN_ID_2))
    await client.expect_silence()
    gate.set()

    events = await client.receive_until("agent.turn.done")
    assert events[-1]["status"] == "completed"
    assert events[-1]["turn_id"] == TURN_ID


# --- the conversation (N7) ------------------------------------------------------------


async def test_conversation_row_at_start_and_ended_at_on_client_close(
    serve: Any, sm: Sessionmaker, customer: int
) -> None:
    client = await serve(StubLlmProvider(final("Salut!")))

    async def started() -> Any:
        found = await rows(sm, "SELECT 1 FROM conversations")
        return found

    await eventually(started)
    row = await conversation(sm)
    assert row.user_id == customer
    assert row.channel == "text"
    assert row.ended_at is None

    await client.close()

    row = await conversation(sm)
    assert row.ended_at is not None
    assert row.ended_at >= row.started_at


async def test_ended_at_on_disconnect_mid_turn(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    llm = HangingLlm(
        tool_round(("get_product", {"product_id": catalog.hoodie})),
        [UsageReport(input_tokens=500, output_tokens=7), HANG],
    )
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    await asyncio.wait_for(llm.hanging.wait(), timeout=10)
    await client.close()

    assert (await conversation(sm)).ended_at is not None
    assert llm.unfinished == 1
    assert [m.role for m in await messages(sm)] == ["user", "tool"]
    assert len([r for r in await ledger_rows(sm) if r.operation == "llm_input"]) == 2


async def test_ended_at_on_a_server_side_close(
    serve: Any, sm: Sessionmaker, catalog: Catalog
) -> None:
    """The server stops the handler (shutdown): the row is still closed."""
    llm = HangingLlm(
        tool_round(("get_product", {"product_id": catalog.hoodie})),
        [UsageReport(input_tokens=500, output_tokens=7), HANG],
    )
    client = await serve(llm)

    await client.send_json(utterance(UTTERANCE))
    await asyncio.wait_for(llm.hanging.wait(), timeout=10)
    client.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await client.task

    assert (await conversation(sm)).ended_at is not None
    assert llm.unfinished == 1


# --- resume and new chat (D-026) ------------------------------------------------------


async def test_reconnect_resumes_the_conversation(
    base_app: FastAPI, sm: Sessionmaker, customer: int, clients: list[WsClient]
) -> None:
    from tests.ws import connect, start, token_for

    first_reply = "Cu ce te pot ajuta?"
    llm = StubLlmProvider(final(first_reply), final("Altceva?"), final("Bun."))
    base_app.dependency_overrides[get_assistant_runtime] = lambda: make_runtime(
        sm, llm, StubEmbeddingProvider()
    )
    try:
        first = await connect(base_app)
        clients.append(first)
        await first.send_json({**start(token_for(customer)), "resume": True})
        assert await first.receive_json() == {
            "type": "conversation.history",
            "v": 1,
            "messages": [],
        }
        await first.send_json(utterance(UTTERANCE))
        await first.receive_until("agent.turn.done")
        await first.close()

        second = await connect(base_app)
        clients.append(second)
        await second.send_json({**start(token_for(customer)), "resume": True})
        assert (await second.receive_json())["messages"] == [
            {"role": "user", "text": UTTERANCE},
            {"role": "assistant", "text": first_reply},
        ]
        await second.send_json(utterance("Și altul?", TURN_ID_2))
        await second.receive_until("agent.turn.done")
        assert [m["content"] for m in llm.calls[1].messages] == [
            UTTERANCE,
            first_reply,
            "Și altul?",
        ]
        assert len(await rows(sm, "SELECT id FROM conversations")) == 1

        await second.send_json({"type": "conversation.new", "v": 1})
        assert (await second.receive_json())["messages"] == []
        await second.send_json(utterance("Salut", TURN_ID))
        await second.receive_until("agent.turn.done")
        assert [m["content"] for m in llm.calls[2].messages] == ["Salut"]
        assert len(await rows(sm, "SELECT id FROM conversations")) == 2
    finally:
        base_app.dependency_overrides.pop(get_assistant_runtime, None)
