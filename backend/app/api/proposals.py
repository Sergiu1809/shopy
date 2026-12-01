"""`/proposals/{id}/*`: the on-screen confirmation and the Face ID step (GH-36;
brief §12.3–§12.6; D-012–D-015; C-001, C-005).

- `screen-confirm`: the tap, from PROPOSED or SCREEN_FALLBACK; revalidates, then
  AWAITING_BIOMETRIC.
- `webauthn/options`: AWAITING_BIOMETRIC only; a fresh 32-byte nonce and a
  `confirm_proposal` challenge = SHA-256(proposal hash ‖ nonce), 5 minutes; request
  options with the caller's passkeys, user verification required.
- `webauthn/verify`: the challenge the client signed, for this proposal, is
  consumed and committed before anything is checked (spent even on failure); the
  credential must be the caller's; py_webauthn checks the signature, origin, RP
  ID, user verification and sign count; then `confirm_proposal` checks the hash
  binding, revalidates, writes the order, takes the stock and moves to PLACING
  with the assertion stored; after that commit the order is paid (GH-37):
  200 `{proposal_id, status, order_id, payment: {status, client_secret?}}`, the
  client secret only when the card needs 3-D Secure. A decline answers 200 with
  status PAYMENT_FAILED and pushes `order.payment_failed`. A cancellation (GH-38)
  moves its order to CANCELLING instead, then refunds it: 200 `{proposal_id,
  status: CANCELLED|CANCELLING, order_id, refund: {status}}`, then one email and
  `order.cancelled`; a refund error is 502 `payments_error` (stays CANCELLING).

Errors: 400 `webauthn_invalid`, 404 `not_found` (also another user's proposal),
409 `proposal_not_open`, `proposal_expired`, `proposal_invalidated` (with
`changes`), `proposal_hash_mismatch`; verify also 503 `payments_unavailable`
(no provider: checked before the challenge is spent) and 502 `payments_error`
(the order stays PLACING). All routes share one per-IP limit.
"""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import base64url_to_bytes

from app.api.assistant import notify_user, order_cancelled, order_payment_failed
from app.auth import webauthn as wa
from app.auth.dependencies import CurrentUser
from app.auth.rate_limit import WEBAUTHN_CONFIRM_IP, client_ip, limit_by_ip
from app.db import get_session
from app.errors import ApiError
from app.mail import MailProvider
from app.models import OrderProposal, WebAuthnChallenge, WebAuthnCredential
from app.orders.cancellation import refund, send_cancellation_email
from app.orders.confirmation import (
    Assertion,
    ConfirmationError,
    Outcome,
    challenge_for,
    confirm_proposal,
    lock_proposal,
    screen_confirm,
)
from app.orders.placing import pay
from app.orders.proposals import expire_if_due
from app.payments import PaymentsError, PaymentsProvider
from app.schemas.webauthn import AuthenticationBody

router = APIRouter(
    prefix="/proposals",
    tags=["proposals"],
    dependencies=[Depends(limit_by_ip(WEBAUTHN_CONFIRM_IP))],
)

Session = Annotated[AsyncSession, Depends(get_session)]
CONFIRM = "confirm_proposal"
NONCE_BYTES = 32
_STATUS = {"not_found": 404}


def _invalid() -> ApiError:
    return ApiError(400, "webauthn_invalid", "The passkey response is not valid.")


def _error(exc: ConfirmationError) -> ApiError:
    extra = {"changes": exc.changes} if exc.changes is not None else None
    return ApiError(_STATUS.get(exc.code, 409), exc.code, exc.message, extra=extra)


async def _settle(db: AsyncSession, outcome: Outcome) -> None:
    """Commit; an expired or invalidated outcome then becomes its 409."""
    await db.commit()
    if outcome.event == "expired":
        raise ApiError(409, "proposal_expired", "The proposal has expired.")
    if outcome.event == "invalidated":
        raise ApiError(
            409,
            "proposal_invalidated",
            "A price, stock or card changed since the proposal.",
            extra={"changes": outcome.changes},
        )


@router.post("/{proposal_id}/screen-confirm")
async def screen_confirm_route(
    proposal_id: int, user: CurrentUser, db: Session
) -> dict[str, Any]:
    try:
        outcome = await screen_confirm(db, user_id=user.id, proposal_id=proposal_id)
    except ConfirmationError as exc:
        await db.rollback()
        raise _error(exc) from None
    await _settle(db, outcome)
    return {
        "proposal_id": outcome.proposal_id,
        "status": outcome.status,
        "expires_at": outcome.expires_at,
    }


@router.post("/{proposal_id}/webauthn/options")
async def confirm_options(
    proposal_id: int, user: CurrentUser, db: Session
) -> dict[str, Any]:
    rp = wa.relying_party()
    try:
        proposal: OrderProposal = await lock_proposal(db, proposal_id, user.id)
    except ConfirmationError as exc:
        await db.rollback()
        raise _error(exc) from None
    if await expire_if_due(db, proposal, datetime.now(UTC)):
        await db.commit()
        raise ApiError(409, "proposal_expired", "The proposal has expired.")
    if proposal.status != "AWAITING_BIOMETRIC":
        await db.rollback()
        raise ApiError(
            409, "proposal_not_open", "The proposal cannot be confirmed in its state."
        )
    nonce = secrets.token_bytes(NONCE_BYTES)
    challenge = challenge_for(proposal.proposal_hash, nonce)
    existing = await db.execute(
        select(WebAuthnCredential.credential_id, WebAuthnCredential.transports)
        .where(WebAuthnCredential.user_id == user.id)
        .order_by(WebAuthnCredential.id)
    )
    allow = [
        wa.ExistingCredential(bytes(row.credential_id), list(row.transports))
        for row in existing
    ]
    db.add(
        WebAuthnChallenge(
            user_id=user.id,
            purpose=CONFIRM,
            challenge=challenge,
            proposal_id=proposal.id,
            nonce=nonce,
            expires_at=func.now() + timedelta(seconds=wa.CHALLENGE_TTL_S),
        )
    )
    await db.commit()
    return wa.authentication_options(rp, challenge=challenge, allow=allow)


@router.post("/{proposal_id}/webauthn/verify")
async def confirm_verify(
    proposal_id: int,
    body: AuthenticationBody,
    request: Request,
    user: CurrentUser,
    db: Session,
) -> dict[str, Any]:
    rp = wa.relying_party()
    payments: PaymentsProvider | None = getattr(request.app.state, "payments", None)
    if payments is None:
        raise ApiError(503, "payments_unavailable", "Payments are not configured.")
    try:
        client_data = base64url_to_bytes(body.response.clientDataJSON)
        authenticator_data = base64url_to_bytes(body.response.authenticatorData)
        signature = base64url_to_bytes(body.response.signature)
        raw_id = base64url_to_bytes(body.rawId)
        signed = wa.client_challenge(client_data)
    except (wa.WebAuthnInvalid, ValueError):
        raise _invalid() from None
    consumed = (
        await db.execute(
            update(WebAuthnChallenge)
            .where(
                WebAuthnChallenge.user_id == user.id,
                WebAuthnChallenge.purpose == CONFIRM,
                WebAuthnChallenge.proposal_id == proposal_id,
                WebAuthnChallenge.challenge == signed,
                WebAuthnChallenge.used_at.is_(None),
                WebAuthnChallenge.expires_at > func.now(),
            )
            .values(used_at=func.now())
            .returning(WebAuthnChallenge.challenge, WebAuthnChallenge.nonce)
        )
    ).one_or_none()
    await db.commit()  # spent, whatever the verification says
    if consumed is None or consumed.nonce is None:
        raise _invalid()
    credential = await db.scalar(
        select(WebAuthnCredential).where(
            WebAuthnCredential.credential_id == raw_id,
            WebAuthnCredential.user_id == user.id,
        )
    )
    if credential is None:
        raise _invalid()
    try:
        verified = wa.verify_authentication(
            rp,
            body.model_dump(exclude_none=True),
            expected_challenge=bytes(consumed.challenge),
            public_key=bytes(credential.public_key),
            sign_count=credential.sign_count,
        )
    except wa.WebAuthnInvalid:
        raise _invalid() from None
    credential.sign_count = verified.new_sign_count
    credential.last_used_at = func.now()
    assertion = Assertion(
        credential_row_id=credential.id,
        challenge=bytes(consumed.challenge),
        nonce=bytes(consumed.nonce),
        authenticator_data=authenticator_data,
        client_data_json=client_data,
        signature=signature,
        user_verified=verified.user_verified,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    try:
        outcome = await confirm_proposal(
            db, user_id=user.id, proposal_id=proposal_id, assertion=assertion
        )
    except ConfirmationError as exc:
        # The assertion was valid: its sign count stays recorded.
        await db.commit()
        raise _error(exc) from None
    await _settle(db, outcome)
    user_id = user.id  # `pay` ends transactions: the row's attributes expire
    if outcome.order_id is None:  # pragma: no cover - PLACING always has an order
        raise ApiError(500, "internal_error", "No order was placed.")
    if outcome.kind == "cancellation":
        mail: MailProvider | None = getattr(request.app.state, "mail", None)
        return await _cancel(db, payments, mail, user_id, outcome, outcome.order_id)
    try:
        payment = await pay(db, payments, outcome.order_id)
    except PaymentsError:
        raise ApiError(
            502, "payments_error", "The payment could not be started."
        ) from None
    if payment.order_status == "PAYMENT_FAILED":
        await notify_user(user_id, order_payment_failed(outcome.order_id))
    paid: dict[str, Any] = {"status": payment.payment_status}
    if payment.client_secret is not None:
        paid["client_secret"] = payment.client_secret
    return {
        "proposal_id": outcome.proposal_id,
        "status": payment.order_status,
        "order_id": outcome.order_id,
        "payment": paid,
    }


async def _cancel(
    db: AsyncSession,
    payments: PaymentsProvider,
    mail: MailProvider | None,
    user_id: int,
    outcome: Outcome,
    order_id: int,
) -> dict[str, Any]:
    """GH-38: refund the CANCELLING order; CANCELLED pushes `order.cancelled`."""
    try:
        done = await refund(db, payments, order_id, outcome.proposal_id)
    except PaymentsError:
        raise ApiError(502, "payments_error", "The refund could not be made.") from None
    if done.order_status == "CANCELLED":
        await send_cancellation_email(db, mail, order_id)
        await notify_user(
            user_id, order_cancelled(order_id, done.order_status, done.total_minor)
        )
    return {
        "proposal_id": outcome.proposal_id,
        "status": done.order_status,
        "order_id": order_id,
        "refund": {"status": done.refund_status},
    }
