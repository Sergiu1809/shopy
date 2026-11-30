"""Order confirmation (GH-36; brief §12.1, §12.3–§12.6, tests 4–12; D-011–D-015,
C-001, C-003, C-005).

- `submit_confirmation_utterance(proposal_id)` classifies the turn's own utterance
  (set by the server, never a model argument): CLEAR_YES revalidates, then
  AWAITING_BIOMETRIC (or INVALIDATED); CLEAR_NO → CANCELLED; AMBIGUOUS counts, the
  second → SCREEN_FALLBACK, where an utterance moves nothing. Every evaluated
  utterance is kept in `order_confirmations.voice_transcripts`.
- `POST /proposals/{id}/screen-confirm` → AWAITING_BIOMETRIC (path screen_fallback).
- `POST /proposals/{id}/webauthn/options` issues a challenge = SHA-256(proposal hash
  ‖ nonce); `/verify` checks the assertion, the hash binding and revalidates, then
  PLACING with the assertion stored. Nothing reaches PLACING without it.
- A new proposal invalidates the open ones of the same conversation (A5).
"""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import ToolContext
from app.auth.tokens import create_access_token
from app.db import get_session
from app.models import OrderProposal
from app.orders.confirmation import (
    TRANSITIONS,
    InvalidTransition,
    transition,
)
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
from tests.llm_data import make_conversation
from tests.stubs import StubPaymentsProvider
from tests.tool_data import Catalog, make_catalog, make_customer
from tests.webauthn_soft import SoftAuthenticator, b64url

ORIGIN = "https://app.test"
TOOL = "submit_confirmation_utterance"
FALLBACK = "Te rog să confirmi comanda pe ecran."
FACE_ID = "Confirmă cu Face ID pe ecran."
CANCELLED = "Am anulat propunerea. Cu ce te mai pot ajuta?"
EXPIRED = "Propunerea a expirat. Vrei să fac una nouă?"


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
async def http(sm: Sessionmaker) -> AsyncIterator[AsyncClient]:
    from app.main import app

    async def _session() -> AsyncIterator[AsyncSession]:
        async with sm() as session:
            yield session

    app.dependency_overrides[get_session] = _session
    # GH-37: the verify step pays; a stub provider, never Stripe (PATTERN-012).
    previous = getattr(app.state, "payments", None)
    app.state.payments = StubPaymentsProvider()
    transport = ASGITransport(app=app, client=("203.0.113.9", 50000))
    try:
        async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.state.payments = previous


def headers(user_id: int) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "User-Agent": "test-agent/1.0",
    }


async def open_proposal(ctx: ToolContext, c: Catalog, buyer: Buyer) -> int:
    await call(ctx, "add_to_cart", variant_id=c.hoodie_s_black, quantity=2)
    await call(ctx, "add_to_cart", variant_id=c.lamp_black, quantity=1)
    result = await call(
        ctx,
        "create_order_proposal",
        address_id=buyer.address_id,
        payment_method_id=buyer.card_id,
    )
    return int(data_of(result, "order_proposal")["id"])


async def say(ctx: ToolContext, proposal_id: int, text: str) -> Any:
    spoken = dataclasses.replace(ctx, utterance=text)
    return await call(spoken, TOOL, proposal_id=proposal_id)


async def said(ctx: ToolContext, proposal_id: int, text: str) -> dict[str, Any]:
    data: dict[str, Any] = data_of(
        await say(ctx, proposal_id, text), "order_confirmation"
    )
    return data


async def status_of(sm: Sessionmaker, proposal_id: int) -> tuple[str, int]:
    [row] = await rows(
        sm,
        "SELECT status, ambiguous_count FROM order_proposals WHERE id = :id",
        id=proposal_id,
    )
    return row.status, row.ambiguous_count


async def confirmation(sm: Sessionmaker, proposal_id: int) -> Any:
    found = await rows(
        sm, "SELECT * FROM order_confirmations WHERE proposal_id = :p", p=proposal_id
    )
    return found[0] if found else None


async def make_due(sm: Sessionmaker, proposal_id: int) -> None:
    await execute(
        sm,
        "UPDATE order_proposals SET expires_at = now() - interval '1 second'"
        " WHERE id = :id",
        id=proposal_id,
    )


async def register(sm: Sessionmaker, user_id: int) -> SoftAuthenticator:
    authenticator = SoftAuthenticator()
    await execute(
        sm,
        "INSERT INTO webauthn_credentials (user_id, credential_id, public_key)"
        " VALUES (:u, :c, :k)",
        u=user_id,
        c=authenticator.credential_id,
        k=authenticator.cose_public_key(),
    )
    return authenticator


# --- the state machine (§12.1) ------------------------------------------------------


def test_transition_table() -> None:
    assert TRANSITIONS == {
        "PROPOSED": frozenset(
            {
                "AWAITING_BIOMETRIC",
                "PROPOSED",
                "SCREEN_FALLBACK",
                "CANCELLED",
                "INVALIDATED",
                "EXPIRED",
            }
        ),
        "SCREEN_FALLBACK": frozenset(
            {"AWAITING_BIOMETRIC", "CANCELLED", "INVALIDATED", "EXPIRED"}
        ),
        "AWAITING_BIOMETRIC": frozenset({"PLACING", "INVALIDATED", "EXPIRED"}),
        "PLACING": frozenset({"PLACED", "PAYMENT_FAILED"}),
    }


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("PROPOSED", "PLACING"),
        ("SCREEN_FALLBACK", "PLACING"),
        ("CANCELLED", "PROPOSED"),
        ("EXPIRED", "AWAITING_BIOMETRIC"),
        ("INVALIDATED", "PLACING"),
        ("PLACED", "CANCELLED"),
        ("AWAITING_BIOMETRIC", "CANCELLED"),
    ],
)
def test_forbidden_transitions(old: str, new: str) -> None:
    proposal = OrderProposal(status=old)
    with pytest.raises(InvalidTransition):
        transition(proposal, new)
    assert proposal.status == old


# --- the voice path (§12.3, tests 4 and 5) ------------------------------------------


async def test_clear_yes_awaits_biometric(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)

    data = await said(ctx, pid, "Da, plasează comanda.")

    assert data["proposal_id"] == pid
    assert data["classification"] == "CLEAR_YES"
    assert data["status"] == "AWAITING_BIOMETRIC"
    assert data["event"] == "confirmation_required"
    assert data["speech"] == FACE_ID
    assert await status_of(sm, pid) == ("AWAITING_BIOMETRIC", 0)
    row = await confirmation(sm, pid)
    assert row.path == "voice"
    assert row.user_id == buyer.user_id
    [entry] = row.voice_transcripts
    assert entry["text"] == "Da, plasează comanda."
    assert entry["classification"] == "CLEAR_YES"
    assert entry["at"]
    assert row.confirmed_at is None and row.signature is None


async def test_clear_no_cancels(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)

    data = await said(ctx, pid, "Nu, anulează.")

    assert (data["classification"], data["status"]) == ("CLEAR_NO", "CANCELLED")
    assert data["event"] is None
    assert data["speech"] == CANCELLED
    assert await status_of(sm, pid) == ("CANCELLED", 0)


async def test_mixed_answer_is_ambiguous_whatever_the_model_says(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    """Test 4: "nu, adică da" stays PROPOSED; the tool takes no classification."""
    pid = await open_proposal(ctx, catalog, buyer)
    proposal = (await rows(sm, "SELECT summary_text FROM order_proposals"))[0]

    data = await said(ctx, pid, "nu, adică da")

    assert data["classification"] == "AMBIGUOUS"
    assert data["status"] == "PROPOSED"
    assert data["event"] == "ambiguous"
    assert data["speech"] == "Nu am înțeles clar. " + proposal.summary_text
    assert await status_of(sm, pid) == ("PROPOSED", 1)
    forged = dataclasses.replace(ctx, utterance="nu, adică da")
    result = await call(forged, TOOL, proposal_id=pid, classification="CLEAR_YES")
    assert error_code(result) == "invalid_arguments"
    assert await status_of(sm, pid) == ("PROPOSED", 1)


async def test_two_ambiguous_answers_fall_back_to_the_screen(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    """Test 5."""
    pid = await open_proposal(ctx, catalog, buyer)
    await said(ctx, pid, "poate")

    data = await said(ctx, pid, "hmm")

    assert (data["status"], data["event"]) == ("SCREEN_FALLBACK", "screen_fallback")
    assert data["speech"] == FALLBACK
    assert await status_of(sm, pid) == ("SCREEN_FALLBACK", 2)

    # A voice yes now moves nothing.
    data = await said(ctx, pid, "da")
    assert data["classification"] == "CLEAR_YES"
    assert data["status"] == "SCREEN_FALLBACK"
    assert await status_of(sm, pid) == ("SCREEN_FALLBACK", 2)
    row = await confirmation(sm, pid)
    assert [t["classification"] for t in row.voice_transcripts] == [
        "AMBIGUOUS",
        "AMBIGUOUS",
        "CLEAR_YES",
    ]

    response = await http.post(
        f"/proposals/{pid}/screen-confirm", headers=headers(buyer.user_id)
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "AWAITING_BIOMETRIC"
    assert response.json()["proposal_id"] == pid
    assert await status_of(sm, pid) == ("AWAITING_BIOMETRIC", 2)
    assert (await confirmation(sm, pid)).path == "screen_fallback"


async def test_tool_errors(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)
    assert error_code(await call(ctx, TOOL, proposal_id=pid)) == "no_utterance"
    assert error_code(await say(ctx, pid + 1000, "da")) == "not_found"
    other = await make_customer(sm, "ion@example.ro")
    stranger = await context_for(sm, other, None)
    assert error_code(await say(stranger, pid, "da")) == "not_found"
    await said(ctx, pid, "nu")
    assert error_code(await say(ctx, pid, "da")) == "proposal_not_open"


async def test_expired_proposal(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)
    await make_due(sm, pid)

    data = await said(ctx, pid, "da")

    assert (data["status"], data["event"]) == ("EXPIRED", "expired")
    assert data["speech"] == EXPIRED
    assert await status_of(sm, pid) == ("EXPIRED", 0)
    response = await http.post(
        f"/proposals/{pid}/screen-confirm", headers=headers(buyer.user_id)
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "proposal_not_open"


async def test_screen_confirm_of_a_due_proposal_is_409_expired(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)
    await make_due(sm, pid)

    response = await http.post(
        f"/proposals/{pid}/screen-confirm", headers=headers(buyer.user_id)
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "proposal_expired"
    assert await status_of(sm, pid) == ("EXPIRED", 0)


async def test_other_users_proposal_is_404(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)
    other = await make_customer(sm, "ion@example.ro")
    for path in ("screen-confirm", "webauthn/options"):
        response = await http.post(f"/proposals/{pid}/{path}", headers=headers(other))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


# --- revalidation (§12.6, tests 6–8) -------------------------------------------------


async def _price(sm: Sessionmaker, variant: int, price: int) -> None:
    await execute(
        sm,
        "UPDATE product_variants SET price_minor = :p WHERE id = :v",
        p=price,
        v=variant,
    )


@pytest.mark.parametrize(
    ("price", "label"), [(29999, "up"), (19999, "down")], ids=["up", "down"]
)
async def test_price_change_invalidates_by_voice(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    price: int,
    label: str,
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)
    await _price(sm, catalog.hoodie_s_black, price)

    data = await said(ctx, pid, "da")

    assert (data["status"], data["event"]) == ("INVALIDATED", "invalidated")
    assert data["changes"] == [
        {
            "variant_id": catalog.hoodie_s_black,
            "name": "Hanorac Nike",
            "field": "price",
            "was": 24999,
            "now": price,
        }
    ]
    assert data["speech"] == (
        "Între timp s-a schimbat prețul sau stocul pentru: Hanorac Nike."
        " Vrei o propunere nouă cu valorile actuale?"
    )
    assert await status_of(sm, pid) == ("INVALIDATED", 0)


async def test_stock_change_invalidates_on_screen_confirm(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)
    await execute(
        sm, "UPDATE product_variants SET stock = 4 WHERE id = :v", v=catalog.lamp_black
    )

    response = await http.post(
        f"/proposals/{pid}/screen-confirm", headers=headers(buyer.user_id)
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "proposal_invalidated"
    assert error["changes"] == [
        {
            "variant_id": catalog.lamp_black,
            "name": "Lampă de birou",
            "field": "stock",
            "was": 2,
            "now": 4,
        }
    ]
    assert await status_of(sm, pid) == ("INVALIDATED", 0)


async def test_archived_variant_invalidates(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)
    await execute(
        sm,
        "UPDATE product_variants SET archived_at = now() WHERE id = :v",
        v=catalog.lamp_black,
    )

    data = await said(ctx, pid, "da")

    assert data["status"] == "INVALIDATED"
    assert [c["field"] for c in data["changes"]] == ["unavailable"]


async def test_deleted_card_invalidates(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)
    await execute(sm, "DELETE FROM payment_methods WHERE id = :id", id=buyer.card_id)

    data = await said(ctx, pid, "da")

    assert data["status"] == "INVALIDATED"
    assert data["changes"] == [{"field": "payment_method"}]


# --- a new proposal invalidates the open ones (A5) ----------------------------------


async def test_new_proposal_invalidates_the_open_one(
    sm: Sessionmaker, ctx: ToolContext, catalog: Catalog, buyer: Buyer
) -> None:
    first = await open_proposal(ctx, catalog, buyer)
    result = await call(
        ctx,
        "create_order_proposal",
        address_id=buyer.address_id,
        payment_method_id=buyer.card_id,
    )
    second = data_of(result, "order_proposal")["id"]

    assert await status_of(sm, first) == ("INVALIDATED", 0)
    assert await status_of(sm, second) == ("PROPOSED", 0)


# --- the Face ID step (§12.4, §12.5, tests 10–12) -----------------------------------


async def awaiting(ctx: ToolContext, catalog: Catalog, buyer: Buyer) -> int:
    pid = await open_proposal(ctx, catalog, buyer)
    await said(ctx, pid, "da")
    return pid


async def options(http: AsyncClient, pid: int, user_id: int) -> dict[str, Any]:
    response = await http.post(
        f"/proposals/{pid}/webauthn/options", headers=headers(user_id)
    )
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


async def verify(
    http: AsyncClient, pid: int, user_id: int, body: dict[str, Any]
) -> Any:
    return await http.post(
        f"/proposals/{pid}/webauthn/verify", json=body, headers=headers(user_id)
    )


async def test_options_bind_the_proposal_hash(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    authenticator = await register(sm, buyer.user_id)
    pid = await awaiting(ctx, catalog, buyer)

    data = await options(http, pid, buyer.user_id)

    assert data["rpId"] == "app.test"
    assert data["userVerification"] == "required"
    assert data["timeout"] == 300_000
    assert [c["id"] for c in data["allowCredentials"]] == [
        b64url(authenticator.credential_id)
    ]
    [row] = await rows(
        sm,
        "SELECT c.challenge, c.nonce, c.purpose, c.proposal_id, p.proposal_hash"
        " FROM webauthn_challenges c JOIN order_proposals p ON p.id = c.proposal_id",
    )
    assert (row.purpose, row.proposal_id) == ("confirm_proposal", pid)
    assert len(row.nonce) == 32
    assert (
        bytes(row.challenge)
        == hashlib.sha256(bytes.fromhex(row.proposal_hash) + bytes(row.nonce)).digest()
    )
    assert data["challenge"] == b64url(bytes(row.challenge))


async def test_options_need_awaiting_biometric(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    pid = await open_proposal(ctx, catalog, buyer)
    response = await http.post(
        f"/proposals/{pid}/webauthn/options", headers=headers(buyer.user_id)
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "proposal_not_open"


async def test_valid_assertion_places(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    authenticator = await register(sm, buyer.user_id)
    pid = await awaiting(ctx, catalog, buyer)
    data = await options(http, pid, buyer.user_id)
    body = authenticator.authenticate(data, origin=ORIGIN)

    response = await verify(http, pid, buyer.user_id, body)

    assert response.status_code == 200, response.text
    order_id = await scalar(sm, "SELECT id FROM orders WHERE proposal_id = :p", p=pid)
    assert response.json() == {
        "proposal_id": pid,
        "status": "PLACING",
        "order_id": order_id,
        "payment": {"status": "succeeded"},
    }
    assert await status_of(sm, pid) == ("PLACING", 0)
    row = await confirmation(sm, pid)
    assert row.path == "voice"
    assert row.user_verified is True
    assert row.confirmed_at is not None
    assert bytes(row.signature) and bytes(row.authenticator_data)
    assert bytes(row.client_data_json)
    assert bytes(row.webauthn_challenge) == bytes(
        (await rows(sm, "SELECT challenge FROM webauthn_challenges"))[0].challenge
    )
    assert row.webauthn_credential_id == await scalar(
        sm, "SELECT id FROM webauthn_credentials"
    )
    assert row.ip == "203.0.113.9"
    assert row.user_agent == "test-agent/1.0"
    [cred] = await rows(sm, "SELECT sign_count, last_used_at FROM webauthn_credentials")
    assert cred.sign_count == 1 and cred.last_used_at is not None
    # GH-37: placing takes the stock (2 → 1).
    stock = await scalar(
        sm, "SELECT stock FROM product_variants WHERE id = :v", v=catalog.lamp_black
    )
    assert stock == 1


async def test_no_placing_without_assertion(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    """Test 10: a yes and the screen tap are not enough, whatever the amount."""
    await execute(sm, "UPDATE product_variants SET price_minor = 1")
    pid = await awaiting(ctx, catalog, buyer)
    await http.post(f"/proposals/{pid}/screen-confirm", headers=headers(buyer.user_id))
    assert await status_of(sm, pid) == ("AWAITING_BIOMETRIC", 0)


@pytest.mark.parametrize(
    "forge",
    [
        {"bad_signature": True},
        {"user_verified": False},
        {"origin": "https://evil.test"},
        {"rp_id": "evil.test"},
        {"client_type": "webauthn.create"},
        {"sign_count": 0},
    ],
    ids=["signature", "uv", "origin", "rp_id", "type", "stale_sign_count"],
)
async def test_forged_assertions_are_rejected(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
    forge: dict[str, Any],
) -> None:
    authenticator = await register(sm, buyer.user_id)
    await execute(sm, "UPDATE webauthn_credentials SET sign_count = 5")
    authenticator.sign_count = 5
    pid = await awaiting(ctx, catalog, buyer)
    data = await options(http, pid, buyer.user_id)
    forge = dict(forge)
    body = authenticator.authenticate(data, origin=forge.pop("origin", ORIGIN), **forge)

    response = await verify(http, pid, buyer.user_id, body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "webauthn_invalid"
    assert await status_of(sm, pid) == ("AWAITING_BIOMETRIC", 0)
    assert (await confirmation(sm, pid)).confirmed_at is None


async def test_other_users_credential_is_rejected(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    await register(sm, buyer.user_id)
    other = await make_customer(sm, "ion@example.ro")
    foreign = await register(sm, other)
    pid = await awaiting(ctx, catalog, buyer)
    data = await options(http, pid, buyer.user_id)

    response = await verify(
        http, pid, buyer.user_id, foreign.authenticate(data, origin=ORIGIN)
    )

    assert response.status_code == 400
    assert await status_of(sm, pid) == ("AWAITING_BIOMETRIC", 0)


async def test_challenge_is_single_use(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    authenticator = await register(sm, buyer.user_id)
    pid = await awaiting(ctx, catalog, buyer)
    data = await options(http, pid, buyer.user_id)
    # A failed attempt spends the challenge.
    failed = await verify(
        http,
        pid,
        buyer.user_id,
        authenticator.authenticate(data, origin=ORIGIN, bad_signature=True),
    )
    assert failed.status_code == 400

    response = await verify(
        http, pid, buyer.user_id, authenticator.authenticate(data, origin=ORIGIN)
    )

    assert response.status_code == 400
    assert await status_of(sm, pid) == ("AWAITING_BIOMETRIC", 0)


async def test_challenge_for_a_cannot_confirm_b(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    """Test 11."""
    authenticator = await register(sm, buyer.user_id)
    first = await awaiting(ctx, catalog, buyer)
    data = await options(http, first, buyer.user_id)
    other_conversation = await make_conversation(sm, buyer.user_id)
    other_ctx = await context_for(sm, buyer.user_id, other_conversation)
    second = await awaiting(other_ctx, catalog, buyer)

    response = await verify(
        http, second, buyer.user_id, authenticator.authenticate(data, origin=ORIGIN)
    )

    assert response.status_code == 400
    assert await status_of(sm, first) == ("AWAITING_BIOMETRIC", 0)
    assert await status_of(sm, second) == ("AWAITING_BIOMETRIC", 0)


async def test_tampered_row_is_a_hash_mismatch(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    authenticator = await register(sm, buyer.user_id)
    pid = await awaiting(ctx, catalog, buyer)
    data = await options(http, pid, buyer.user_id)
    await execute(
        sm, "UPDATE order_proposals SET total_minor = 1 WHERE id = :id", id=pid
    )

    response = await verify(
        http, pid, buyer.user_id, authenticator.authenticate(data, origin=ORIGIN)
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "proposal_hash_mismatch"
    assert await status_of(sm, pid) == ("AWAITING_BIOMETRIC", 0)


async def test_price_change_before_verify_invalidates(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    authenticator = await register(sm, buyer.user_id)
    pid = await awaiting(ctx, catalog, buyer)
    data = await options(http, pid, buyer.user_id)
    await _price(sm, catalog.lamp_black, 16000)

    response = await verify(
        http, pid, buyer.user_id, authenticator.authenticate(data, origin=ORIGIN)
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "proposal_invalidated"
    assert error["changes"][0]["field"] == "price"
    assert await status_of(sm, pid) == ("INVALIDATED", 0)


async def test_expired_before_verify(
    sm: Sessionmaker,
    ctx: ToolContext,
    catalog: Catalog,
    buyer: Buyer,
    http: AsyncClient,
) -> None:
    authenticator = await register(sm, buyer.user_id)
    pid = await awaiting(ctx, catalog, buyer)
    data = await options(http, pid, buyer.user_id)
    await make_due(sm, pid)

    response = await verify(
        http, pid, buyer.user_id, authenticator.authenticate(data, origin=ORIGIN)
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "proposal_expired"
    assert await status_of(sm, pid) == ("EXPIRED", 0)


async def test_expire_if_due_uses_the_transition_rules() -> None:
    from app.orders.proposals import expire_if_due

    class _Session:
        async def flush(self) -> None:
            return None

    proposal = OrderProposal(
        status="PLACING", expires_at=datetime.now(UTC) - timedelta(minutes=1)
    )
    assert await expire_if_due(_Session(), proposal, datetime.now(UTC)) is False  # type: ignore[arg-type]
    assert proposal.status == "PLACING"
