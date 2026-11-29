"""`/me`: the caller's own account (Q14) and preferences (GH-20 N14, N15).

Every route reads the user from the token (`CurrentUser`, PATTERN-007); none takes a
user id. Never the password hash or Stripe ID.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentUser
from app.db import get_session
from app.models import UserPreferences
from app.schemas.auth import MeOut
from app.schemas.preferences import PreferencesBody, PreferencesOut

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
