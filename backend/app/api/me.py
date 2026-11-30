"""`/me`: the caller's own account (Q14), preferences (GH-20 N14, N15) and passkeys
(GH-34: listed without key material; another user's passkey is a 404, A6).

Every route reads the user from the token (`CurrentUser`, PATTERN-007); none takes a
user id. Never the password hash or Stripe ID.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentUser
from app.db import get_session
from app.errors import ApiError
from app.models import UserPreferences, WebAuthnCredential
from app.schemas.auth import MeOut
from app.schemas.preferences import PreferencesBody, PreferencesOut
from app.schemas.webauthn import PasskeyOut

router = APIRouter(tags=["me"])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/me")
async def me(user: CurrentUser) -> MeOut:
    return MeOut(
        id=user.id, email=user.email, role=user.role, created_at=user.created_at
    )


@router.get("/me/preferences")
async def get_preferences(user: CurrentUser, db: Session) -> PreferencesOut:
    """The saved preferences; empty ones when none were saved (no row is written)."""
    row = await db.get(UserPreferences, user.id)
    if row is None:
        return PreferencesOut(sizes={}, preferred_brands=[])
    return PreferencesOut(sizes=row.sizes, preferred_brands=row.preferred_brands)


@router.put("/me/preferences")
async def put_preferences(
    body: PreferencesBody, user: CurrentUser, db: Session
) -> PreferencesOut:
    """Replaces both fields; creates the row on the first save."""
    values = {"sizes": dict(body.sizes), "preferred_brands": body.preferred_brands}
    statement = (
        insert(UserPreferences)
        .values(user_id=user.id, **values)
        .on_conflict_do_update(index_elements=["user_id"], set_=values)
        .returning(UserPreferences.sizes, UserPreferences.preferred_brands)
    )
    saved = (await db.execute(statement)).one()
    await db.commit()
    return PreferencesOut(sizes=saved.sizes, preferred_brands=saved.preferred_brands)


@router.get("/me/passkeys")
async def list_passkeys(user: CurrentUser, db: Session) -> list[PasskeyOut]:
    rows = await db.scalars(
        select(WebAuthnCredential)
        .where(WebAuthnCredential.user_id == user.id)
        .order_by(WebAuthnCredential.id)
    )
    return [PasskeyOut.model_validate(r, from_attributes=True) for r in rows]


@router.delete("/me/passkeys/{passkey_id}", status_code=204)
async def delete_passkey(passkey_id: int, user: CurrentUser, db: Session) -> Response:
    """The last passkey may go too (A4): the order-time check is GH-36/37."""
    deleted = await db.scalar(
        delete(WebAuthnCredential)
        .where(
            WebAuthnCredential.id == passkey_id,
            WebAuthnCredential.user_id == user.id,
        )
        .returning(WebAuthnCredential.id)
    )
    if deleted is None:
        raise ApiError(404, "not_found", "Passkey not found.")
    await db.commit()
    return Response(status_code=204)
