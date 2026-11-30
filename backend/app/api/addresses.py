"""`/me/addresses` (GH-33 A2, A3; C-001, PATTERN-007): the caller's own addresses.

Another user's address is a 404. Writes that move the default lock the caller's
user row first, so concurrent requests cannot leave two defaults or none (the
partial unique index is the backstop). The first address is the default; deleting
the default promotes the remaining address with the lowest id. Never added by voice
(D-016): no agent tool reaches these routes.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentUser
from app.db import get_session
from app.errors import ApiError
from app.models import Address, User
from app.schemas.addresses import AddressBody, AddressOut, AddressPatch

router = APIRouter(prefix="/me/addresses", tags=["me"])

Session = Annotated[AsyncSession, Depends(get_session)]


def _out(address: Address) -> AddressOut:
    return AddressOut.model_validate(address, from_attributes=True)


async def lock_user(db: AsyncSession, user_id: int) -> None:
    await db.execute(select(User.id).where(User.id == user_id).with_for_update())


async def _owned(db: AsyncSession, user_id: int, address_id: int) -> Address:
    address = await db.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    )
    if address is None:
        raise ApiError(404, "not_found", "Address not found.")
    return address


@router.get("")
async def list_addresses(user: CurrentUser, db: Session) -> list[AddressOut]:
    rows = await db.scalars(
        select(Address).where(Address.user_id == user.id).order_by(Address.id)
    )
    return [_out(a) for a in rows]


@router.post("", status_code=201)
async def create_address(
    body: AddressBody, user: CurrentUser, db: Session
) -> AddressOut:
    await lock_user(db, user.id)
    has_default = await db.scalar(
        select(Address.id).where(Address.user_id == user.id, Address.is_default)
    )
    address = Address(
        user_id=user.id, is_default=has_default is None, **body.model_dump()
    )
    db.add(address)
    await db.flush()
    await db.refresh(address)
    await db.commit()
    return _out(address)


@router.patch("/{address_id}")
async def update_address(
    address_id: int, body: AddressPatch, user: CurrentUser, db: Session
) -> AddressOut:
    address = await _owned(db, user.id, address_id)
    for name, value in body.model_dump(exclude_unset=True).items():
        setattr(address, name, value)
    await db.commit()
    return _out(address)


@router.post("/{address_id}/default")
async def set_default_address(
    address_id: int, user: CurrentUser, db: Session
) -> AddressOut:
    await lock_user(db, user.id)
    address = await _owned(db, user.id, address_id)
    if not address.is_default:
        await db.execute(
            update(Address)
            .where(Address.user_id == user.id, Address.is_default)
            .values(is_default=False)
        )
        address.is_default = True
        await db.flush()
    await db.commit()
    return _out(address)


@router.delete("/{address_id}", status_code=204)
async def delete_address(address_id: int, user: CurrentUser, db: Session) -> Response:
    await lock_user(db, user.id)
    address = await _owned(db, user.id, address_id)
    was_default = address.is_default
    await db.delete(address)
    await db.flush()
    if was_default:
        successor = await db.scalar(
            select(Address)
            .where(Address.user_id == user.id)
            .order_by(Address.id)
            .limit(1)
        )
        if successor is not None:
            successor.is_default = True
    await db.commit()
    return Response(status_code=204)
