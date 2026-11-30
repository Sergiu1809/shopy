"""`/me/orders`: the caller's orders (GH-37; C-001, brief test 16).

- `GET /me/orders`: newest first, `{id, status, total_minor, created_at, placed_at}`.
- `GET /me/orders/{id}`: the full view (lines, amounts, address, card brand and last
  4, delivery estimate). Another user's order is 404 `not_found`.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentUser
from app.db import get_session
from app.errors import ApiError
from app.models import Order
from app.orders.placing import order_view
from app.orders.proposals import rfc3339

router = APIRouter(prefix="/me/orders", tags=["orders"])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("")
async def list_orders(user: CurrentUser, db: Session) -> list[dict[str, Any]]:
    orders = await db.scalars(
        select(Order)
        .where(Order.user_id == user.id)
        .order_by(Order.created_at.desc(), Order.id.desc())
    )
    return [
        {
            "id": o.id,
            "status": o.status,
            "total_minor": o.total_minor,
            "created_at": rfc3339(o.created_at),
            "placed_at": None if o.placed_at is None else rfc3339(o.placed_at),
        }
        for o in orders
    ]


@router.get("/{order_id}")
async def get_order(order_id: int, user: CurrentUser, db: Session) -> dict[str, Any]:
    view = await order_view(db, user.id, order_id)
    if view is None:
        raise ApiError(404, "not_found", "No order with this id.")
    return view
