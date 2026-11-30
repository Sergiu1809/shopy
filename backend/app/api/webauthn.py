"""`/webauthn/register/*`: passkey registration (GH-34; brief §12.5, §14; C-001).

Options store a fresh 32-byte `register` challenge (5 minutes, A3). Verify finds the
challenge the client signed among the caller's own unused, unexpired ones and
consumes it in one `UPDATE … RETURNING`, committed before the signature is checked:
a challenge is spent even when the verification fails. A bad response is 400
`webauthn_invalid`; a credential id already registered (by anyone) is 409
`credential_exists`. Both routes share one per-IP limit (30 per 15 minutes).
"""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import base64url_to_bytes

from app.auth import webauthn as wa
from app.auth.dependencies import CurrentUser
from app.auth.rate_limit import WEBAUTHN_REGISTER_IP, limit_by_ip
from app.db import get_session
from app.errors import ApiError
from app.models import WebAuthnChallenge, WebAuthnCredential
from app.schemas.webauthn import PasskeyOut, RegistrationBody

router = APIRouter(
    prefix="/webauthn",
    tags=["webauthn"],
    dependencies=[Depends(limit_by_ip(WEBAUTHN_REGISTER_IP))],
)

Session = Annotated[AsyncSession, Depends(get_session)]
REGISTER = "register"


def _invalid() -> ApiError:
    return ApiError(400, "webauthn_invalid", "The passkey response is not valid.")


@router.post("/register/options")
async def register_options(user: CurrentUser, db: Session) -> dict[str, object]:
    rp = wa.relying_party()
    existing = await db.execute(
        select(WebAuthnCredential.credential_id, WebAuthnCredential.transports)
        .where(WebAuthnCredential.user_id == user.id)
        .order_by(WebAuthnCredential.id)
    )
    challenge = wa.new_challenge()
    db.add(
        WebAuthnChallenge(
            user_id=user.id,
            purpose=REGISTER,
            challenge=challenge,
            expires_at=func.now() + timedelta(seconds=wa.CHALLENGE_TTL_S),
        )
    )
    await db.commit()
    return wa.registration_options(
        rp,
        user_handle=user.id.to_bytes(8, "big"),
        user_name=user.email,
        challenge=challenge,
        exclude=[
            wa.ExistingCredential(bytes(row.credential_id), list(row.transports))
            for row in existing
        ],
    )


@router.post("/register/verify", status_code=201)
async def register_verify(
    body: RegistrationBody, user: CurrentUser, db: Session
) -> PasskeyOut:
    rp = wa.relying_party()
    try:
        signed = wa.client_challenge(base64url_to_bytes(body.response.clientDataJSON))
    except (wa.WebAuthnInvalid, ValueError):
        raise _invalid() from None
    consumed = await db.scalar(
        update(WebAuthnChallenge)
        .where(
            WebAuthnChallenge.user_id == user.id,
            WebAuthnChallenge.purpose == REGISTER,
            WebAuthnChallenge.challenge == signed,
            WebAuthnChallenge.used_at.is_(None),
            WebAuthnChallenge.expires_at > func.now(),
        )
        .values(used_at=func.now())
        .returning(WebAuthnChallenge.challenge)
    )
    await db.commit()  # spent, whatever the verification says
    if consumed is None:
        raise _invalid()
    try:
        verified = wa.verify_registration(
            rp, body.model_dump(exclude_none=True), bytes(consumed)
        )
    except wa.WebAuthnInvalid:
        raise _invalid() from None
    row = (
        await db.execute(
            insert(WebAuthnCredential)
            .values(
                user_id=user.id,
                credential_id=verified.credential_id,
                public_key=verified.public_key,
                sign_count=verified.sign_count,
                transports=list(dict.fromkeys(body.response.transports)),
            )
            .on_conflict_do_nothing(index_elements=["credential_id"])
            .returning(
                WebAuthnCredential.id,
                WebAuthnCredential.transports,
                WebAuthnCredential.created_at,
                WebAuthnCredential.last_used_at,
            )
        )
    ).one_or_none()
    if row is None:
        await db.rollback()
        raise ApiError(409, "credential_exists", "This passkey is already registered.")
    await db.commit()
    return PasskeyOut.model_validate(row, from_attributes=True)
