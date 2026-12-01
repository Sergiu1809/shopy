"""Cancellation by voice (GH-38; brief §12.8, §14 test 13; D-017; C-001, C-002,
C-003, C-005, PATTERN-012).

- `create_cancellation_proposal` on the caller's own PLACED order makes a
  `cancellation` proposal: the order's lines and total, a fixed Romanian summary,
  the hash over the C-005 snapshot plus `order_id`. Any other order state is
  `order_not_cancellable`; another user's order is `not_found`.
- The same §12.1 machine and Face ID step: the order must still be PLACED at every
  step, else the proposal is INVALIDATED with an `order_status` change.
- Verify refunds (key `cancel-<proposal id>`), the order goes CANCELLING →
  CANCELLED with its stock back, one Romanian email and `order.cancelled`.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import ToolContext
from app.db import get_session
from app.payments import PaymentsError
from tests.agent_data import tool_round
from tests.checkout_data import (
    Buyer,
    Sessionmaker,
    call,
    context_for,
    data_of,
    error_code,
    make_buyer,
)
from tests.conftest import BASE_URL
from tests.indexing_data import execute, rows, scalar
from tests.stubs import (
    StubEmbeddingProvider,
    StubLlmProvider,
    StubMailProvider,
    StubPaymentsProvider,
)
from tests.test_confirmation import ORIGIN, awaiting, options, register, verify
from tests.test_stripe_webhook import SECRET, signature
from tests.tool_data import Catalog, make_catalog, make_customer
from tests.ws import (
    TURN_ID,
    WsClient,
    make_runtime,
    open_session,
    runtime_override,
    utterance,
)

TOOL = "create_cancellation_proposal"
ANSWER = "submit_confirmation_utterance"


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
async def ctx(sm: Sessionmaker, buyer: Buyer) -> ToolContext:
    return await context_for(sm, buyer.user_id, buyer.conversation_id)


@pytest.fixture
def stripe_stub() -> StubPaymentsProvider:
    return StubPaymentsProvider()


@pytest.fixture
def mail() -> StubMailProvider:
    return StubMailProvider()


@pytest.fixture
async def http(
    sm: Sessionmaker, stripe_stub: StubPaymentsProvider, mail: StubMailProvider
) -> AsyncIterator[AsyncClient]:
    from app.main import app

    async def _session() -> AsyncIterator[AsyncSession]:
        async with sm() as session:
            yield session

    app.dependency_overrides[get_session] = _session
    saved = {name: getattr(app.state, name, None) for name in ("payments", "mail")}
    app.state.payments = stripe_stub
    app.state.mail = mail
    transport = ASGITransport(app=app, client=("203.0.113.9", 50000))
    try:
        async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_session, None)
        for name, value in saved.items():
            setattr(app.state, name, value)


@pytest.fixture
async def sockets() -> AsyncIterator[list[WsClient]]:
    opened: list[WsClient] = []
    yield opened
    for client in opened:
        await client.stop()


@pytest.fixture
def no_llm(sm: Sessionmaker) -> Iterator[None]:
    from app.main import app

    with runtime_override(app, make_runtime(sm, None, None)):
        yield


async def stock(sm: Sessionmaker, variant: int) -> int:
    value: int = await scalar(
        sm, "SELECT stock FROM product_variants WHERE id = :v", v=variant
    )
    return value


async def order_of(sm: Sessionmaker, order_id: int) -> Any:
    [row] = await rows(sm, "SELECT * FROM orders WHERE id = :o", o=order_id)
    return row


async def proposal_row(sm: Sessionmaker, pid: int) -> Any:
    [row] = await rows(sm, "SELECT * FROM order_proposals WHERE id = :p", p=pid)
    return row


async def set_order_status(sm: Sessionmaker, order_id: int, status: str) -> None:
    await execute(
        sm, "UPDATE orders SET status = :s WHERE id = :o", s=status, o=order_id
    )


async def placed_order(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> int:
    """An order through Face ID, then PLACED as the webhook would leave it."""
    authenticator = await register(sm, buyer.user_id)
    pid = await awaiting(ctx, catalog, buyer)
    body = authenticator.authenticate(
        await options(http, pid, buyer.user_id), origin=ORIGIN
    )
    response = await verify(http, pid, buyer.user_id, body)
    assert response.status_code == 200, response.text
    order_id = int(response.json()["order_id"])
    await execute(
        sm,
        "UPDATE orders SET status = 'PLACED', placed_at = now() WHERE id = :o",
        o=order_id,
    )
    await execute(
        sm, "UPDATE order_proposals SET status = 'PLACED' WHERE id = :p", p=pid
    )
    return order_id


async def propose(ctx: ToolContext, order_id: int) -> dict[str, Any]:
    data: dict[str, Any] = data_of(
        await call(ctx, TOOL, order_id=order_id), "order_proposal"
    )
    return data


async def answer(ctx: ToolContext, pid: int, text: str) -> dict[str, Any]:
    spoken = dataclasses.replace(ctx, utterance=text)
    data: dict[str, Any] = data_of(
        await call(spoken, ANSWER, proposal_id=pid), "order_confirmation"
    )
    return data


def lei(minor: int) -> str:
    return f"{minor // 100},{minor % 100:02d}"


def expected_summary(order_id: int, total_minor: int) -> str:
    return (
        f"Anulez comanda #{order_id}: 2 bucăți Hanorac Nike; 1 bucată Lampă de"
        f" birou. Suma de {lei(total_minor)} lei se returnează pe cardul Visa care"
        " se termină în 4242. Confirmi anularea?"
    )


# --- the proposal -----------------------------------------------------------------


async def test_cancellation_proposal_of_a_placed_order(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    from app.orders.canonical import proposal_hash
    from app.orders.proposals import snapshot

    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    order = await order_of(sm, order_id)

    data = await propose(ctx, order_id)

    row = await proposal_row(sm, data["id"])
    assert row.kind == "cancellation"
    assert row.order_id == order_id
    assert row.status == "PROPOSED"
    assert row.payment_method_id is None
    assert (row.subtotal_minor, row.shipping_minor, row.total_minor) == (
        order.subtotal_minor,
        order.shipping_minor,
        order.total_minor,
    )
    assert row.address_snapshot == order.address_snapshot
    items = await rows(
        sm,
        "SELECT variant_id, quantity, unit_price_minor FROM proposal_items"
        " WHERE proposal_id = :p ORDER BY variant_id",
        p=row.id,
    )
    assert [(i.variant_id, i.quantity, i.unit_price_minor) for i in items] == sorted(
        [(catalog.hoodie_s_black, 2, 24999), (catalog.lamp_black, 1, 15000)]
    )
    assert row.summary_text == expected_summary(order_id, order.total_minor)
    assert data["summary_text"] == row.summary_text
    assert data["kind"] == "cancellation"
    assert data["order_id"] == order_id
    hashed = snapshot(
        items=[(i.variant_id, i.quantity, i.unit_price_minor) for i in items],
        subtotal_minor=row.subtotal_minor,
        shipping_minor=row.shipping_minor,
        total_minor=row.total_minor,
        payment_method_id=None,
        address=row.address_snapshot,
        expires_at=row.expires_at,
        order_id=order_id,
    )
    assert hashed["order_id"] == str(order_id)
    assert row.proposal_hash == proposal_hash(hashed)
    assert row.proposal_hash not in json.dumps(data)


@pytest.mark.parametrize("status", ["SHIPPED", "PLACING", "CANCELLED"])
async def test_13_only_a_placed_order_is_cancellable(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    status: str,
) -> None:
    """Brief test 13: a shipped (or otherwise not placed) order is refused."""
    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    await set_order_status(sm, order_id, status)

    result = await call(ctx, TOOL, order_id=order_id)

    assert error_code(result) == "order_not_cancellable"
    assert (
        await scalar(
            sm, "SELECT count(*) FROM order_proposals WHERE kind = 'cancellation'"
        )
        == 0
    )


async def test_other_users_order_is_not_found(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    other = await make_buyer(sm, await make_customer(sm, "ion@example.ro"))
    their_ctx = await context_for(sm, other.user_id, other.conversation_id)

    assert error_code(await call(their_ctx, TOOL, order_id=order_id)) == "not_found"
    assert error_code(await call(ctx, TOOL, order_id=order_id + 1000)) == "not_found"


async def test_new_cancellation_invalidates_the_open_proposal(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    first = (await propose(ctx, order_id))["id"]

    second = (await propose(ctx, order_id))["id"]

    assert (await proposal_row(sm, first)).status == "INVALIDATED"
    assert (await proposal_row(sm, second)).status == "PROPOSED"


# --- the socket -------------------------------------------------------------------


async def test_ws_reads_the_summary_and_sends_proposal_created(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    sockets: list[WsClient],
) -> None:
    from app.main import app

    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    llm = StubLlmProvider(tool_round((TOOL, {"order_id": order_id})))
    base: FastAPI = app
    with runtime_override(base, make_runtime(sm, llm, StubEmbeddingProvider())):
        client = await open_session(base, buyer.user_id)
        sockets.append(client)
        await client.send_json(utterance("Anulează comanda."))
        events = await client.receive_until("agent.turn.done")

    [row] = await rows(
        sm, "SELECT id, summary_text FROM order_proposals WHERE kind = 'cancellation'"
    )
    assert [e["type"] for e in events] == [
        "agent.text.delta",
        "proposal.created",
        "agent.turn.done",
    ]
    assert events[0]["text"] == row.summary_text
    created = events[1]
    assert created["turn_id"] == TURN_ID
    assert created["proposal"]["id"] == row.id
    assert created["proposal"]["kind"] == "cancellation"
    assert created["proposal"]["order_id"] == order_id
    assert created["proposal"]["summary_text"] == row.summary_text


# --- the answer -------------------------------------------------------------------


async def test_answers_move_the_cancellation(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    order_id = await placed_order(sm, ctx, catalog, buyer, http)

    yes = (await propose(ctx, order_id))["id"]
    assert (await answer(ctx, yes, "da"))["status"] == "AWAITING_BIOMETRIC"

    no = (await propose(ctx, order_id))["id"]
    said = await answer(ctx, no, "nu")
    assert said["status"] == "CANCELLED"
    assert (await order_of(sm, order_id)).status == "PLACED"

    unsure = (await propose(ctx, order_id))["id"]
    assert (await answer(ctx, unsure, "poate"))["status"] == "PROPOSED"
    assert (await answer(ctx, unsure, "hmm"))["status"] == "SCREEN_FALLBACK"


async def test_shipped_before_yes_invalidates(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    pid = (await propose(ctx, order_id))["id"]
    await set_order_status(sm, order_id, "SHIPPED")

    said = await answer(ctx, pid, "da")

    assert said["status"] == "INVALIDATED"
    assert said["changes"] == [
        {"field": "order_status", "was": "PLACED", "now": "SHIPPED"}
    ]
    assert said["speech"] == (
        f"Comanda #{order_id} nu mai poate fi anulată, pentru că nu mai este în"
        " starea plasată."
    )


# --- Face ID and the refund -------------------------------------------------------


async def awaiting_cancellation(
    sm: Sessionmaker, ctx: ToolContext, order_id: int
) -> int:
    pid = int((await propose(ctx, order_id))["id"])
    assert (await answer(ctx, pid, "da"))["status"] == "AWAITING_BIOMETRIC"
    return pid


async def test_shipped_before_verify_is_409_without_refund(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
) -> None:
    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    pid = await awaiting_cancellation(sm, ctx, order_id)
    authenticator = await register(sm, buyer.user_id)
    body = authenticator.authenticate(
        await options(http, pid, buyer.user_id), origin=ORIGIN
    )
    await set_order_status(sm, order_id, "SHIPPED")

    response = await verify(http, pid, buyer.user_id, body)

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "proposal_invalidated"
    assert error["changes"] == [
        {"field": "order_status", "was": "PLACED", "now": "SHIPPED"}
    ]
    assert (await proposal_row(sm, pid)).status == "INVALIDATED"
    assert "create_refund" not in stripe_stub.names()
    assert (await order_of(sm, order_id)).status == "SHIPPED"


async def test_face_id_is_bound_to_the_cancellation_hash(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
) -> None:
    from app.orders.confirmation import challenge_for

    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    pid = await awaiting_cancellation(sm, ctx, order_id)
    authenticator = await register(sm, buyer.user_id)
    await options(http, pid, buyer.user_id)
    [challenge] = await rows(
        sm,
        "SELECT challenge, nonce FROM webauthn_challenges WHERE proposal_id = :p",
        p=pid,
    )
    stored = (await proposal_row(sm, pid)).proposal_hash
    assert bytes(challenge.challenge) == challenge_for(stored, bytes(challenge.nonce))

    data = await options(http, pid, buyer.user_id)
    await execute(sm, "UPDATE order_proposals SET total_minor = 1 WHERE id = :p", p=pid)
    response = await verify(
        http, pid, buyer.user_id, authenticator.authenticate(data, origin=ORIGIN)
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "proposal_hash_mismatch"
    assert "create_refund" not in stripe_stub.names()


async def test_verify_refunds_and_cancels(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
    mail: StubMailProvider,
    sockets: list[WsClient],
    no_llm: None,
) -> None:
    from app.main import app

    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    assert await stock(sm, catalog.hoodie_s_black) == 3
    assert await stock(sm, catalog.lamp_black) == 1
    pid = await awaiting_cancellation(sm, ctx, order_id)
    authenticator = await register(sm, buyer.user_id)
    mine = await open_session(app, buyer.user_id)
    sockets.append(mine)
    body = authenticator.authenticate(
        await options(http, pid, buyer.user_id), origin=ORIGIN
    )

    response = await verify(http, pid, buyer.user_id, body)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "proposal_id": pid,
        "status": "CANCELLED",
        "order_id": order_id,
        "refund": {"status": "succeeded"},
    }
    order = await order_of(sm, order_id)
    [refund] = [args for name, args in stripe_stub.calls if name == "create_refund"]
    assert refund == {
        "payment_intent_id": order.stripe_payment_intent_id,
        "idempotency_key": f"cancel-{pid}",
        "order_id": order_id,
    }
    assert order.status == "CANCELLED"
    assert order.cancelled_at is not None
    assert order.stripe_refund_id == "re_test1"
    assert order.cancellation_emailed_at is not None
    assert await stock(sm, catalog.hoodie_s_black) == 5
    assert await stock(sm, catalog.lamp_black) == 2
    assert (await proposal_row(sm, pid)).status == "PLACED"
    [confirmed] = await rows(
        sm, "SELECT * FROM order_confirmations WHERE proposal_id = :p", p=pid
    )
    assert confirmed.confirmed_at is not None
    assert bytes(confirmed.signature) and confirmed.user_verified is True
    [sent] = mail.sent
    assert sent.to == "ana@example.ro"
    assert sent.subject == f"Comanda #{order_id} a fost anulată"
    assert f"Suma de {lei(order.total_minor)} lei" in sent.text
    assert "Hanorac Nike" in sent.text and "4242" in sent.text
    assert await mine.receive_json() == {
        "type": "order.cancelled",
        "v": 1,
        "order_id": order_id,
        "status": "CANCELLED",
        "total_minor": order.total_minor,
    }


async def test_refund_failure_leaves_cancelling(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
    mail: StubMailProvider,
    sockets: list[WsClient],
    no_llm: None,
) -> None:
    from app.main import app

    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    pid = await awaiting_cancellation(sm, ctx, order_id)
    authenticator = await register(sm, buyer.user_id)
    mine = await open_session(app, buyer.user_id)
    sockets.append(mine)
    body = authenticator.authenticate(
        await options(http, pid, buyer.user_id), origin=ORIGIN
    )
    stripe_stub.refund_error = PaymentsError("Stripe refund failed.")

    response = await verify(http, pid, buyer.user_id, body)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "payments_error"
    order = await order_of(sm, order_id)
    assert order.status == "CANCELLING"
    assert order.stripe_refund_id is None
    assert (await proposal_row(sm, pid)).status == "PLACING"
    assert await stock(sm, catalog.lamp_black) == 1
    assert mail.sent == []
    await mine.expect_silence()


# --- the hash and the webhook -----------------------------------------------------


def test_order_snapshot_has_no_order_id() -> None:
    """Existing order-proposal hashes stay byte-identical (C-005)."""
    from datetime import UTC, datetime

    from app.orders.proposals import snapshot

    value = snapshot(
        items=[(1, 1, 100)],
        subtotal_minor=100,
        shipping_minor=0,
        total_minor=100,
        payment_method_id=2,
        address={"city": "Cluj"},
        expires_at=datetime(2026, 12, 1, tzinfo=UTC),
    )

    assert "order_id" not in value


async def test_late_success_webhook_leaves_a_cancelled_order(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    mail: StubMailProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    order_id = await placed_order(sm, ctx, catalog, buyer, http)
    pid = await awaiting_cancellation(sm, ctx, order_id)
    authenticator = await register(sm, buyer.user_id)
    body = authenticator.authenticate(
        await options(http, pid, buyer.user_id), origin=ORIGIN
    )
    assert (await verify(http, pid, buyer.user_id, body)).status_code == 200
    sent = len(mail.sent)
    payload = json.dumps(
        {
            "id": "evt_late",
            "object": "event",
            "type": "payment_intent.succeeded",
            "data": {
                "object": {
                    "id": "pi_test1",
                    "object": "payment_intent",
                    "metadata": {"order_id": str(order_id)},
                }
            },
        }
    ).encode()

    result = await http.post(
        "/webhooks/stripe",
        content=payload,
        headers={
            "Content-Type": "application/json",
            "Stripe-Signature": signature(payload),
        },
    )

    assert result.status_code == 200, result.text
    order = await order_of(sm, order_id)
    assert order.status == "CANCELLED"
    assert await stock(sm, catalog.lamp_black) == 2
    assert len(mail.sent) == sent
