"""Placing, payment, the confirmation email and order status (GH-37; brief §7,
§12.7, §12.9, §14 tests 14 and 16; C-001, C-002, C-003, C-004, PATTERN-012).

- The verify step places in the same transaction as PLACING: an order with its
  lines, the stock taken. After that commit it creates the PaymentIntent (key
  str(proposal id), amount the total, currency ron) and answers with its status;
  a client secret only when the card needs 3-D Secure.
- A decline at creation fails the order and gives the stock back; another Stripe
  error leaves it PLACING (502). No provider: 503 before the challenge is spent.
- The webhook moves PLACING orders only: succeeded → PLACED, then one Romanian
  email; failed → PAYMENT_FAILED, stock back once. Replays change nothing.
- `get_order_status` and `GET /me/orders[/{id}]` show only the caller's orders.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import ToolContext
from app.db import get_session
from app.payments import PaymentsError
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
from tests.llm_data import scalar_insert
from tests.stubs import StubMailProvider, StubPaymentsProvider
from tests.test_confirmation import (
    ORIGIN,
    awaiting,
    headers,
    options,
    register,
    verify,
)
from tests.test_stripe_webhook import SECRET, signature
from tests.tool_data import Catalog, make_catalog, make_customer
from tests.ws import WsClient, make_runtime, open_session, runtime_override

WEBHOOK = "/webhooks/stripe"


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
def webhook_secret(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    return SECRET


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


async def stock(sm: Sessionmaker, variant: int) -> int:
    value: int = await scalar(
        sm, "SELECT stock FROM product_variants WHERE id = :v", v=variant
    )
    return value


async def order_row(sm: Sessionmaker, pid: int) -> Any:
    [row] = await rows(sm, "SELECT * FROM orders WHERE proposal_id = :p", p=pid)
    return row


async def proposal_status(sm: Sessionmaker, pid: int) -> str:
    value: str = await scalar(
        sm, "SELECT status FROM order_proposals WHERE id = :p", p=pid
    )
    return value


async def place(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> tuple[int, Any]:
    """A proposal through Face ID; the proposal id and the verify response."""
    authenticator = await register(sm, buyer.user_id)
    pid = await awaiting(ctx, catalog, buyer)
    body = authenticator.authenticate(
        await options(http, pid, buyer.user_id), origin=ORIGIN
    )
    return pid, await verify(http, pid, buyer.user_id, body)


def event(kind: str, order_id: Any, pi: str = "pi_test1") -> bytes:
    return json.dumps(
        {
            "id": f"evt_{kind}_{order_id}",
            "object": "event",
            "type": f"payment_intent.{kind}",
            "data": {
                "object": {
                    "id": pi,
                    "object": "payment_intent",
                    "metadata": {"order_id": str(order_id)},
                }
            },
        }
    ).encode()


async def deliver(http: AsyncClient, payload: bytes) -> Any:
    return await http.post(
        WEBHOOK,
        content=payload,
        headers={
            "Content-Type": "application/json",
            "Stripe-Signature": signature(payload),
        },
    )


# --- placing and paying -----------------------------------------------------------


async def test_verify_places_the_order_and_pays(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
) -> None:
    pid, response = await place(sm, ctx, catalog, buyer, http)

    assert response.status_code == 200, response.text
    order = await order_row(sm, pid)
    assert response.json() == {
        "proposal_id": pid,
        "status": "PLACING",
        "order_id": order.id,
        "payment": {"status": "succeeded"},
    }
    [proposal] = await rows(sm, "SELECT * FROM order_proposals WHERE id = :p", p=pid)
    assert order.user_id == buyer.user_id
    assert order.status == "PLACING"
    assert (order.subtotal_minor, order.shipping_minor, order.total_minor) == (
        proposal.subtotal_minor,
        proposal.shipping_minor,
        proposal.total_minor,
    )
    assert order.address_snapshot == proposal.address_snapshot
    assert (order.payment_method_brand, order.payment_method_last4) == (
        "visa",
        "4242",
    )
    assert order.stripe_payment_intent_id == "pi_test1"
    assert order.placed_at is None and order.confirmation_emailed_at is None
    items = await rows(
        sm,
        "SELECT variant_id, product_name_snapshot, quantity, unit_price_minor"
        " FROM order_items WHERE order_id = :o ORDER BY variant_id",
        o=order.id,
    )
    assert sorted((i.variant_id, i.quantity, i.unit_price_minor) for i in items) == (
        sorted([(catalog.hoodie_s_black, 2, 24999), (catalog.lamp_black, 1, 15000)])
    )
    assert all(i.product_name_snapshot for i in items)
    assert await stock(sm, catalog.hoodie_s_black) == 3
    assert await stock(sm, catalog.lamp_black) == 1
    # The variant version is not bumped by a sale (D-014).
    versions = await rows(
        sm,
        "SELECT version FROM product_variants WHERE id IN (:a, :b)",
        a=catalog.hoodie_s_black,
        b=catalog.lamp_black,
    )
    assert {v.version for v in versions} == {1}
    [(name, args)] = [c for c in stripe_stub.calls if c[0] == "create_payment_intent"]
    assert args["idempotency_key"] == str(pid)
    assert args["amount_minor"] == proposal.total_minor
    assert args["currency"] == "ron"
    assert args["order_id"] == order.id
    assert args["proposal_id"] == pid


async def test_14_double_confirm_makes_one_order(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
) -> None:
    """Brief test 14: two signed confirmations, one order, one charge."""
    authenticator = await register(sm, buyer.user_id)
    pid = await awaiting(ctx, catalog, buyer)
    first = authenticator.authenticate(
        await options(http, pid, buyer.user_id), origin=ORIGIN
    )
    second = authenticator.authenticate(
        await options(http, pid, buyer.user_id), origin=ORIGIN
    )

    one = await verify(http, pid, buyer.user_id, first)
    two = await verify(http, pid, buyer.user_id, second)

    assert one.status_code == 200, one.text
    assert two.status_code == 409
    assert two.json()["error"]["code"] == "proposal_not_open"
    assert await scalar(sm, "SELECT count(*) FROM orders") == 1
    assert stripe_stub.names().count("create_payment_intent") == 1
    assert await stock(sm, catalog.lamp_black) == 1


async def test_14_paying_twice_reuses_the_payment_intent(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
) -> None:
    """The idempotency key is the proposal id: a retried payment is the same one."""
    from app.orders.placing import pay

    pid, response = await place(sm, ctx, catalog, buyer, http)
    order_id = response.json()["order_id"]

    async with sm() as session:
        again = await pay(session, stripe_stub, order_id)

    assert again.payment_intent_id == "pi_test1"
    keys = [
        args["idempotency_key"]
        for name, args in stripe_stub.calls
        if name == "create_payment_intent"
    ]
    assert keys == [str(pid), str(pid)]
    assert await scalar(sm, "SELECT count(*) FROM orders") == 1
    assert (await order_row(sm, pid)).stripe_payment_intent_id == "pi_test1"


async def test_3ds_returns_the_client_secret(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
) -> None:
    stripe_stub.intent_status = "requires_action"

    pid, response = await place(sm, ctx, catalog, buyer, http)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "PLACING"
    assert response.json()["payment"] == {
        "status": "requires_action",
        "client_secret": "pi_test1_secret_stub",
    }
    assert (await order_row(sm, pid)).status == "PLACING"
    assert await proposal_status(sm, pid) == "PLACING"


async def test_decline_fails_the_order_and_restores_stock(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
) -> None:
    stripe_stub.decline = True

    pid, response = await place(sm, ctx, catalog, buyer, http)

    assert response.status_code == 200, response.text
    order = await order_row(sm, pid)
    assert response.json() == {
        "proposal_id": pid,
        "status": "PAYMENT_FAILED",
        "order_id": order.id,
        "payment": {"status": "declined"},
    }
    assert order.status == "PAYMENT_FAILED"
    assert await proposal_status(sm, pid) == "PAYMENT_FAILED"
    assert await stock(sm, catalog.hoodie_s_black) == 5
    assert await stock(sm, catalog.lamp_black) == 2


async def test_other_stripe_error_leaves_placing(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
) -> None:
    stripe_stub.fail_with = PaymentsError("Stripe PaymentIntent creation failed.")

    pid, response = await place(sm, ctx, catalog, buyer, http)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "payments_error"
    order = await order_row(sm, pid)
    assert order.status == "PLACING"
    assert await proposal_status(sm, pid) == "PLACING"
    assert await stock(sm, catalog.lamp_black) == 1


async def test_no_payments_provider_is_503_and_keeps_the_challenge(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    from app.main import app

    authenticator = await register(sm, buyer.user_id)
    pid = await awaiting(ctx, catalog, buyer)
    body = authenticator.authenticate(
        await options(http, pid, buyer.user_id), origin=ORIGIN
    )
    app.state.payments = None

    response = await verify(http, pid, buyer.user_id, body)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "payments_unavailable"
    assert await scalar(
        sm,
        "SELECT used_at IS NULL FROM webauthn_challenges WHERE proposal_id = :p",
        p=pid,
    )
    assert await proposal_status(sm, pid) == "AWAITING_BIOMETRIC"
    assert await scalar(sm, "SELECT count(*) FROM orders") == 0


# --- the webhook ------------------------------------------------------------------


async def test_succeeded_webhook_places_and_emails_once(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    mail: StubMailProvider,
    webhook_secret: str,
) -> None:
    pid, response = await place(sm, ctx, catalog, buyer, http)
    order_id = response.json()["order_id"]

    first = await deliver(http, event("succeeded", order_id))
    replay = await deliver(http, event("succeeded", order_id))

    assert first.status_code == 200, first.text
    assert replay.status_code == 200, replay.text
    order = await order_row(sm, pid)
    assert order.status == "PLACED"
    assert order.placed_at is not None
    assert order.confirmation_emailed_at is not None
    assert await proposal_status(sm, pid) == "PLACED"
    [sent] = mail.sent
    assert sent.to == "ana@example.ro"
    assert f"#{order_id}" in sent.subject
    assert f"#{order_id}" in sent.text
    total = order.total_minor
    lei = f"{total // 100},{total % 100:02d}"
    assert lei in sent.text
    for part in (
        "Str. Lalelelor 5",
        "Cluj-Napoca",
        "4242",
        "2–4 zile lucrătoare",
        "249,99",
        "150,00",
    ):
        assert part in sent.text, part


async def test_succeeded_webhook_without_mail_still_places(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    webhook_secret: str,
) -> None:
    from app.main import app

    pid, response = await place(sm, ctx, catalog, buyer, http)
    app.state.mail = None

    result = await deliver(http, event("succeeded", response.json()["order_id"]))

    assert result.status_code == 200, result.text
    order = await order_row(sm, pid)
    assert order.status == "PLACED"
    assert order.confirmation_emailed_at is None


async def test_mail_failure_is_500_and_redelivery_sends(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    mail: StubMailProvider,
    webhook_secret: str,
) -> None:
    from app.mail import MailError

    pid, response = await place(sm, ctx, catalog, buyer, http)
    payload = event("succeeded", response.json()["order_id"])
    mail.fail_with = MailError("SMTP send failed.")

    failed = await deliver(http, payload)

    assert failed.status_code == 500
    order = await order_row(sm, pid)
    assert order.status == "PLACED"
    assert order.confirmation_emailed_at is None

    mail.fail_with = None
    again = await deliver(http, payload)

    assert again.status_code == 200, again.text
    assert len(mail.sent) == 1
    assert (await order_row(sm, pid)).confirmation_emailed_at is not None


async def test_failed_webhook_restores_stock_once(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    mail: StubMailProvider,
    webhook_secret: str,
) -> None:
    pid, response = await place(sm, ctx, catalog, buyer, http)
    order_id = response.json()["order_id"]
    assert await stock(sm, catalog.lamp_black) == 1

    for _ in range(2):
        result = await deliver(http, event("payment_failed", order_id))
        assert result.status_code == 200, result.text

    assert (await order_row(sm, pid)).status == "PAYMENT_FAILED"
    assert await proposal_status(sm, pid) == "PAYMENT_FAILED"
    assert await stock(sm, catalog.lamp_black) == 2
    assert await stock(sm, catalog.hoodie_s_black) == 5
    # A late success changes nothing.
    late = await deliver(http, event("succeeded", order_id))
    assert late.status_code == 200
    assert (await order_row(sm, pid)).status == "PAYMENT_FAILED"
    assert mail.sent == []


async def test_webhook_for_an_unknown_order_is_acknowledged(
    http: AsyncClient, webhook_secret: str
) -> None:
    for order_id in (999999, "not-a-number"):
        result = await deliver(http, event("succeeded", order_id))
        assert result.status_code == 200, result.text
        assert result.json() == {"received": True}


# --- the socket push --------------------------------------------------------------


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


async def test_order_events_reach_only_the_owner(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    webhook_secret: str,
    sockets: list[WsClient],
    no_llm: None,
) -> None:
    from app.main import app

    other = await make_customer(sm, "ion@example.ro")
    mine = await open_session(app, buyer.user_id)
    theirs = await open_session(app, other)
    sockets.extend([mine, theirs])
    pid, response = await place(sm, ctx, catalog, buyer, http)
    order_id = response.json()["order_id"]

    await deliver(http, event("succeeded", order_id))

    total = (await order_row(sm, pid)).total_minor
    assert await mine.receive_json() == {
        "type": "order.placed",
        "v": 1,
        "order_id": order_id,
        "status": "PLACED",
        "total_minor": total,
    }
    await theirs.expect_silence()


async def test_decline_pushes_payment_failed(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    stripe_stub: StubPaymentsProvider,
    sockets: list[WsClient],
    no_llm: None,
) -> None:
    from app.main import app

    mine = await open_session(app, buyer.user_id)
    sockets.append(mine)
    stripe_stub.decline = True

    _, response = await place(sm, ctx, catalog, buyer, http)

    assert await mine.receive_json() == {
        "type": "order.payment_failed",
        "v": 1,
        "order_id": response.json()["order_id"],
    }


# --- get_order_status -------------------------------------------------------------


async def test_get_order_status(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    assert error_code(await call(ctx, "get_order_status")) == "no_orders"
    pid, response = await place(sm, ctx, catalog, buyer, http)
    order_id = response.json()["order_id"]
    order = await order_row(sm, pid)

    latest = data_of(await call(ctx, "get_order_status"), "order")
    named = data_of(await call(ctx, "get_order_status", order_id=order_id), "order")

    assert latest == named
    assert latest["order_id"] == order_id
    assert latest["status"] == "PLACING"
    assert latest["total_minor"] == order.total_minor
    assert latest["subtotal_minor"] == order.subtotal_minor
    assert latest["shipping_minor"] == order.shipping_minor
    assert latest["delivery_estimate"] == "2–4 zile lucrătoare"
    assert sorted((i["quantity"], i["unit_price_minor"]) for i in latest["items"]) == [
        (1, 15000),
        (2, 24999),
    ]
    assert all(
        set(i) == {"name", "quantity", "unit_price_minor"} for i in latest["items"]
    )
    assert (
        error_code(await call(ctx, "get_order_status", order_id=order_id + 1000))
        == "not_found"
    )


async def test_get_order_status_hides_other_users_orders(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    _, response = await place(sm, ctx, catalog, buyer, http)
    order_id = response.json()["order_id"]
    other = await make_buyer(sm, await make_customer(sm, "ion@example.ro"))
    their_ctx = await context_for(sm, other.user_id, other.conversation_id)

    assert (
        error_code(await call(their_ctx, "get_order_status", order_id=order_id))
        == "not_found"
    )
    assert error_code(await call(their_ctx, "get_order_status")) == "no_orders"


def test_order_amounts_are_priced_for_the_guard() -> None:
    from app.agent.orchestrator import PRICED_SOURCES

    assert "order" in PRICED_SOURCES


# --- test 16: the orders routes ---------------------------------------------------


async def test_16_orders_routes_show_only_the_callers_orders(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    pid, response = await place(sm, ctx, catalog, buyer, http)
    order_id = response.json()["order_id"]
    order = await order_row(sm, pid)
    other = await make_customer(sm, "ion@example.ro")

    listed = await http.get("/me/orders", headers=headers(buyer.user_id))
    one = await http.get(f"/me/orders/{order_id}", headers=headers(buyer.user_id))
    theirs = await http.get("/me/orders", headers=headers(other))
    hidden = await http.get(f"/me/orders/{order_id}", headers=headers(other))
    anonymous = await http.get("/me/orders")

    assert listed.status_code == 200, listed.text
    [row] = listed.json()
    assert row["id"] == order_id
    assert row["status"] == "PLACING"
    assert row["total_minor"] == order.total_minor
    assert row["created_at"] and row["placed_at"] is None
    assert one.status_code == 200, one.text
    body = one.json()
    assert body["id"] == order_id
    assert body["payment_method"] == {"brand": "visa", "last4": "4242"}
    assert body["address"]["street"] == "Str. Lalelelor 5"
    assert body["delivery_estimate"] == "2–4 zile lucrătoare"
    assert len(body["items"]) == 2
    assert theirs.status_code == 200 and theirs.json() == []
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "not_found"
    assert anonymous.status_code == 401


async def test_orders_list_is_newest_first(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    _, response = await place(sm, ctx, catalog, buyer, http)
    first = response.json()["order_id"]
    await execute(
        sm,
        "UPDATE orders SET created_at = created_at - interval '1 day' WHERE id = :o",
        o=first,
    )
    # A second order, written directly: the list only reads rows.
    await execute(
        sm,
        "INSERT INTO orders (user_id, proposal_id, status, subtotal_minor,"
        " shipping_minor, total_minor, address_snapshot, payment_method_brand,"
        " payment_method_last4)"
        " SELECT user_id, :p, 'PAYMENT_FAILED', 1, 0, 1, address_snapshot,"
        " 'visa', '4242' FROM orders WHERE id = :o",
        p=await _another_proposal(sm, first),
        o=first,
    )

    listed = await http.get("/me/orders", headers=headers(buyer.user_id))

    ids = [row["id"] for row in listed.json()]
    assert ids[-1] == first and len(ids) == 2


async def _another_proposal(sm: Sessionmaker, order_id: int) -> int:
    return await scalar_insert(
        sm,
        "INSERT INTO order_proposals (user_id, conversation_id, kind, status,"
        " address_snapshot, subtotal_minor, shipping_minor, total_minor,"
        " summary_text, proposal_hash, expires_at)"
        " SELECT user_id, conversation_id, 'order', 'PAYMENT_FAILED',"
        " address_snapshot, 1, 0, 1, '', repeat('a', 64), now()"
        " FROM order_proposals WHERE id ="
        " (SELECT proposal_id FROM orders WHERE id = :o) RETURNING id",
        o=order_id,
    )
