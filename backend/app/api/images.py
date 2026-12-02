"""`GET /images/{id}`: an image's bytes from object storage (Q-019).

No auth: an `<img>` cannot send the bearer token, and the images are the store's
public catalog. Store-scoped like `/products`: another store's image is a 404.
"""

import mimetypes
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.products import store_id
from app.db import get_session
from app.errors import ApiError
from app.models import Product, ProductImage
from app.schemas.catalog import BIGINT_MAX
from app.storage import Storage, get_storage

router = APIRouter(prefix="/images", tags=["images"])


@router.get("/{image_id}")
async def get_image(
    image_id: Annotated[int, Path(ge=1, le=BIGINT_MAX)],
    db: Annotated[AsyncSession, Depends(get_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> Response:
    store = await store_id(db)
    key = await db.scalar(
        select(ProductImage.storage_key)
        .join(Product, Product.id == ProductImage.product_id)
        .where(ProductImage.id == image_id, Product.store_id == store)
    )
    data = None if key is None else await storage.get(key)
    if key is None or data is None:
        raise ApiError(404, "not_found", "Image not found.")
    return Response(
        data,
        media_type=mimetypes.guess_type(key)[0] or "application/octet-stream",
        headers={
            "Cache-Control": "public, max-age=86400",
            "X-Content-Type-Options": "nosniff",
            # An SVG opened directly must not run script.
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        },
    )
