"""Confirming an order proposal (GH-36; brief §12.1, §12.3–§12.6; D-011–D-015,
C-005).

Every status write goes through `transition`, which allows only the §12.1 moves in
`TRANSITIONS`. Each entry point runs in the caller's transaction and starts by
locking the proposal (`FOR UPDATE`); a proposal at or past `expires_at` is moved to
EXPIRED first.

- `submit_utterance`: classifies the customer's own words (never the model's) and
  appends them to the confirmation record. CLEAR_YES revalidates, then
  AWAITING_BIOMETRIC (path voice) or INVALIDATED; CLEAR_NO cancels; AMBIGUOUS
  counts, and the second one moves to SCREEN_FALLBACK, where words move nothing.
- `screen_confirm`: the on-screen tap, from PROPOSED or SCREEN_FALLBACK; revalidates,
  then AWAITING_BIOMETRIC (path screen_fallback).
- `confirm_proposal`: after a verified assertion. AWAITING_BIOMETRIC and unexpired;
  the challenge must equal SHA-256(recomputed hash ‖ nonce); revalidates; stores
  the assertion, writes the order and takes the stock (`placing.place_order`,
  GH-37), then moves to PLACING. Payment follows the commit (`placing.pay`).

Revalidation (`revalidate`) locks the variants `FOR UPDATE` in id order: a price
that differs (up or down), a stock that differs from `stock_at_proposal` or is
below the quantity, an archived variant, or a card that is gone invalidates (A8).
A cancellation proposal (GH-38) holds while its order is PLACED; at verify its order
moves to CANCELLING instead of an order being written (the refund follows the
commit, `cancellation.refund`).
"""

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import texts
from app.agent.confirmation_classifier import Classification, classify
from app.models import (
    OrderConfirmation,
    OrderProposal,
    PaymentMethod,
    Product,
    ProductVariant,
    ProposalItem,
)
from app.orders.cancellation import order_changes, start_cancellation
from app.orders.placing import place_order
from app.orders.proposals import TRANSITIONS as TRANSITIONS
from app.orders.proposals import InvalidTransition as InvalidTransition
from app.orders.proposals import recompute_hash, rfc3339
from app.orders.proposals import transition as transition

ANSWERABLE = frozenset({"PROPOSED", "SCREEN_FALLBACK"})
AMBIGUOUS_LIMIT = 2  # the second ambiguous answer falls back to the screen


class ConfirmationError(Exception):
    """A request the proposal's state does not allow; `code` is the C-001 code."""

    def __init__(
        self, code: str, message: str, changes: list[dict[str, Any]] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.changes = changes


def _not_found() -> ConfirmationError:
    return ConfirmationError("not_found", "No proposal with this id.")


def _not_open() -> ConfirmationError:
    return ConfirmationError(
        "proposal_not_open", "The proposal cannot be confirmed in its state."
    )


@dataclass(frozen=True)
class Outcome:
    """What an answer did: the tool result and the socket event come from it.
    `event`: ambiguous, screen_fallback, confirmation_required, invalidated,
    expired, or None (cancelled)."""

    proposal_id: int
    status: str
    event: str | None
    speech: str
    classification: Classification | None = None
    ambiguous_count: int = 0
    expires_at: str = ""
    changes: list[dict[str, Any]] = field(default_factory=list)
    order_id: int | None = None  # set when the proposal reached PLACING (GH-37)
    kind: str = "order"  # GH-38: or "cancellation"


async def lock_proposal(
    session: AsyncSession, proposal_id: int, user_id: int
) -> OrderProposal:
    proposal = await session.scalar(
        select(OrderProposal)
        .where(OrderProposal.id == proposal_id, OrderProposal.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if proposal is None:
        raise _not_found()
    return proposal


def _expire_if_due(proposal: OrderProposal, now: datetime) -> bool:
    if now < proposal.expires_at or "EXPIRED" not in TRANSITIONS.get(
        proposal.status, frozenset()
    ):
        return False
    transition(proposal, "EXPIRED")
    return True


async def revalidate(
    session: AsyncSession, proposal: OrderProposal
) -> list[dict[str, Any]]:
    """What changed since the proposal (A8); empty when it still holds. A
    cancellation holds while its order is PLACED (GH-38 A7)."""
    if proposal.kind == "cancellation":
        return await order_changes(session, proposal)
    rows = await session.execute(
        select(ProposalItem, ProductVariant, Product.name)
        .join(ProductVariant, ProductVariant.id == ProposalItem.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(ProposalItem.proposal_id == proposal.id)
        .order_by(ProductVariant.id)
        .with_for_update(of=ProductVariant)
    )
    changes: list[dict[str, Any]] = []
    for row in rows:
        item: ProposalItem = row.ProposalItem
        variant: ProductVariant = row.ProductVariant

        base = {"variant_id": variant.id, "name": row.name}
        if variant.archived_at is not None:
            changes.append({**base, "field": "unavailable", "was": None, "now": None})
            continue
        if variant.price_minor != item.unit_price_minor:
            changes.append(
                {
                    **base,
                    "field": "price",
                    "was": item.unit_price_minor,
                    "now": variant.price_minor,
                }
            )
        if variant.stock != item.stock_at_proposal or variant.stock < item.quantity:
            changes.append(
                {
                    **base,
                    "field": "stock",
                    "was": item.stock_at_proposal,
                    "now": variant.stock,
                }
            )
    card = None
    if proposal.payment_method_id is not None:
        card = await session.scalar(
            select(PaymentMethod.id).where(
                PaymentMethod.id == proposal.payment_method_id,
                PaymentMethod.user_id == proposal.user_id,
            )
        )
    if card is None:
        changes.append({"field": "payment_method"})
    return changes


async def _record(
    session: AsyncSession, proposal: OrderProposal, path: str
) -> OrderConfirmation:
    """The proposal's confirmation row, made on first use (A6)."""
    row = await session.scalar(
        select(OrderConfirmation)
        .where(OrderConfirmation.proposal_id == proposal.id)
        .execution_options(populate_existing=True)
    )
    if row is None:
        row = OrderConfirmation(
            proposal_id=proposal.id,
            user_id=proposal.user_id,
            path=path,
            voice_transcripts=[],
        )
        session.add(row)
    return row


def _invalidated_speech(proposal: OrderProposal, changes: list[dict[str, Any]]) -> str:
    if any(c.get("field") == "order_status" for c in changes):
        return texts.CANCELLATION_REFUSED.format(order_id=proposal.order_id)
    names = [c.get("name", texts.CARD_NAME) for c in changes]
    return texts.PROPOSAL_INVALIDATED.format(names=", ".join(dict.fromkeys(names)))


def _outcome(proposal: OrderProposal, **fields: Any) -> Outcome:
    return Outcome(
        proposal_id=proposal.id,
        status=proposal.status,
        kind=proposal.kind,
        ambiguous_count=proposal.ambiguous_count,
        expires_at=rfc3339(proposal.expires_at),
        **fields,
    )


def _expired(proposal: OrderProposal, **fields: Any) -> Outcome:
    return _outcome(proposal, event="expired", speech=texts.PROPOSAL_EXPIRED, **fields)


async def _to_biometric(
    session: AsyncSession, proposal: OrderProposal, path: str, **fields: Any
) -> Outcome:
    changes = await revalidate(session, proposal)
    if changes:
        transition(proposal, "INVALIDATED")
        return _outcome(
            proposal,
            event="invalidated",
            speech=_invalidated_speech(proposal, changes),
            changes=changes,
            **fields,
        )
    transition(proposal, "AWAITING_BIOMETRIC")
    row = await _record(session, proposal, path)
    row.path = path
    return _outcome(
        proposal,
        event="confirmation_required",
        speech=texts.CONFIRM_FACE_ID,
        **fields,
    )


async def submit_utterance(
    session: AsyncSession,
    *,
    user_id: int,
    proposal_id: int,
    text: str,
    conversation_id: int | None = None,
    now: datetime | None = None,
) -> Outcome:
    """The customer's answer to a proposal of this conversation (when given)."""
    moment = now or datetime.now(UTC)
    proposal = await lock_proposal(session, proposal_id, user_id)
    if conversation_id is not None and proposal.conversation_id != conversation_id:
        raise _not_found()
    if _expire_if_due(proposal, moment):
        await session.flush()
        return _expired(proposal)
    if proposal.status not in ANSWERABLE:
        raise _not_open()

    classification = classify(text)
    row = await _record(session, proposal, "voice")
    row.voice_transcripts = [
        *row.voice_transcripts,
        {"text": text, "classification": classification, "at": rfc3339(moment)},
    ]
    fields: dict[str, Any] = {"classification": classification}
    if proposal.status == "SCREEN_FALLBACK":
        outcome = _outcome(
            proposal, event="screen_fallback", speech=texts.CONFIRM_ON_SCREEN, **fields
        )
    elif classification == "CLEAR_YES":
        outcome = await _to_biometric(session, proposal, "voice", **fields)
    elif classification == "CLEAR_NO":
        transition(proposal, "CANCELLED")
        outcome = _outcome(
            proposal, event=None, speech=texts.PROPOSAL_CANCELLED, **fields
        )
    else:
        proposal.ambiguous_count += 1
        if proposal.ambiguous_count >= AMBIGUOUS_LIMIT:
            transition(proposal, "SCREEN_FALLBACK")
            outcome = _outcome(
                proposal,
                event="screen_fallback",
                speech=texts.CONFIRM_ON_SCREEN,
                **fields,
            )
        else:
            transition(proposal, "PROPOSED")
            outcome = _outcome(
                proposal,
                event="ambiguous",
                speech=texts.AMBIGUOUS_PREFIX + proposal.summary_text,
                **fields,
            )
    await session.flush()
    return outcome


async def screen_confirm(
    session: AsyncSession,
    *,
    user_id: int,
    proposal_id: int,
    now: datetime | None = None,
) -> Outcome:
    """The on-screen tap. Returns the outcome; an expired proposal is an outcome
    too (the caller commits, then answers 409)."""
    proposal = await lock_proposal(session, proposal_id, user_id)
    if _expire_if_due(proposal, now or datetime.now(UTC)):
        await session.flush()
        return _expired(proposal)
    if proposal.status not in ANSWERABLE:
        raise _not_open()
    outcome = await _to_biometric(session, proposal, "screen_fallback")
    await session.flush()
    return outcome


def challenge_for(proposal_hash: str, nonce: bytes) -> bytes:
    """SHA-256(proposal hash bytes ‖ nonce) (brief §12.5; A7)."""
    return hashlib.sha256(bytes.fromhex(proposal_hash) + nonce).digest()


@dataclass(frozen=True)
class Assertion:
    credential_row_id: int
    challenge: bytes
    nonce: bytes
    authenticator_data: bytes
    client_data_json: bytes
    signature: bytes
    user_verified: bool
    ip: str | None
    user_agent: str | None


async def confirm_proposal(
    session: AsyncSession,
    *,
    user_id: int,
    proposal_id: int,
    assertion: Assertion,
    now: datetime | None = None,
) -> Outcome:
    """A verified assertion → PLACING, in one transaction. Expired and
    invalidated are outcomes (their state change must be committed); a wrong
    state or a hash mismatch is a `ConfirmationError` and changes nothing."""
    moment = now or datetime.now(UTC)
    proposal = await lock_proposal(session, proposal_id, user_id)
    if _expire_if_due(proposal, moment):
        await session.flush()
        return _expired(proposal)
    if proposal.status != "AWAITING_BIOMETRIC":
        raise _not_open()
    recomputed = await recompute_hash(session, proposal.id)
    if recomputed is None or challenge_for(recomputed, assertion.nonce) != (
        assertion.challenge
    ):
        raise ConfirmationError(
            "proposal_hash_mismatch", "The proposal changed since the challenge."
        )
    # `recompute_hash` reloads the row: lock again before writing.
    proposal = await lock_proposal(session, proposal_id, user_id)
    changes = await revalidate(session, proposal)
    if changes:
        transition(proposal, "INVALIDATED")
        await session.flush()
        return _outcome(
            proposal,
            event="invalidated",
            speech=_invalidated_speech(proposal, changes),
            changes=changes,
        )
    row = await _record(session, proposal, "voice")
    row.webauthn_credential_id = assertion.credential_row_id
    row.webauthn_challenge = assertion.challenge
    row.authenticator_data = assertion.authenticator_data
    row.client_data_json = assertion.client_data_json
    row.signature = assertion.signature
    row.user_verified = assertion.user_verified
    row.ip = assertion.ip
    row.user_agent = assertion.user_agent
    row.confirmed_at = moment
    if proposal.kind == "cancellation" and proposal.order_id is not None:
        order_id = proposal.order_id
        await start_cancellation(session, order_id)  # GH-38: refund after commit
    else:
        order_id = await place_order(session, proposal)
    transition(proposal, "PLACING")
    await session.flush()
    return _outcome(proposal, event=None, speech="", order_id=order_id)
