"""`/products`: the store's products for any signed-in user (GH-26 B6, B7, N13, A25;
C-001, PATTERN-007, Q-019).

One store in v1: the lowest `stores.id` (GH-20 A16); a product of another store is a
404 like an unknown one. Prices and stock are read live (D-010). `product_cards` and
`product_images` also serve the assistant socket's `ui.*` events.
"""

from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentUser
from app.db import get_session
from app.errors import ApiError
from app.models import Category, Product, ProductImage, ProductVariant, Store
from app.schemas.catalog import BIGINT_MAX
from app.schemas.products import (
    CategoryOut,
    ImageOut,
    ImagesOut,
    ProductCardOut,
    ProductPublicOut,
    VariantCardOut,
)

router = APIRouter(prefix="/products", tags=["products"])

Session = Annotated[AsyncSession, Depends(get_session)]
ProductId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]

PRODUCT_NOT_FOUND = "Product not found."


async def store_id(db: AsyncSession) -> int | None:
    """The single store (brief §7: one row in v1)."""
    found: int | None = await db.scalar(select(Store.id).order_by(Store.id).limit(1))
    return found


async def _variants(
    db: AsyncSession, product_ids: Sequence[int]
) -> dict[int, list[VariantCardOut]]:
    rows = await db.scalars(
        select(ProductVariant)
        .where(
            ProductVariant.product_id.in_(product_ids),
            ProductVariant.archived_at.is_(None),  # Q-017
        )
        .order_by(ProductVariant.id)
    )
    found: dict[int, list[VariantCardOut]] = {pid: [] for pid in product_ids}
    for v in rows:
        found[v.product_id].append(
            VariantCardOut(
                id=v.id,
                attributes=v.attributes,
                price_minor=v.price_minor,
                stock=v.stock,
            )
        )
    return found


async def product_cards(
    db: AsyncSession, store: int, ids: Sequence[int]
) -> list[ProductCardOut]:
    """Cards in the order of `ids`; ids not in the store (or deleted) are skipped."""
    if not ids:
        return []
    products = {
        p.id: p
        for p in await db.scalars(
            select(Product).where(Product.id.in_(ids), Product.store_id == store)
        )
    }
    variants = await _variants(db, list(products))
    return [
        ProductCardOut(
            id=p.id,
            name=p.name,
            brand=p.brand,
            rating_avg=p.rating_avg,
            rating_count=p.rating_count,
            variants=variants[p.id],
        )
        for p in (products.get(i) for i in dict.fromkeys(ids))
        if p is not None
    ]


async def product_images(
    db: AsyncSession, store: int, product_id: int
) -> ImagesOut | None:
    """The product's images by position, without URL or storage key (Q-019); None
    when the product is not in the store."""
    found = await db.scalar(
        select(Product.id).where(Product.id == product_id, Product.store_id == store)
    )
    if found is None:
        return None
    rows = await db.execute(
        select(ProductImage.id, ProductImage.alt_text, ProductImage.position)
        .where(ProductImage.product_id == product_id)
        .order_by(ProductImage.position, ProductImage.id)
    )
    return ImagesOut(
        product_id=product_id,
        images=[
            ImageOut(id=r.id, alt_text=r.alt_text, position=r.position) for r in rows
        ],
    )


def _not_found() -> ApiError:
    return ApiError(404, "not_found", PRODUCT_NOT_FOUND)


@router.get("/{product_id}")
async def get_product(
    product_id: ProductId, user: CurrentUser, db: Session
) -> ProductPublicOut:
    store = await store_id(db)
    row = (
        await db.execute(
            select(Product, Category.slug, Category.name.label("category_name"))
            .join(Category, Category.id == Product.category_id)
            .where(Product.id == product_id, Product.store_id == store)
        )
    ).one_or_none()
    if row is None:
        raise _not_found()
    product: Product = row.Product
    variants = await _variants(db, [product.id])
    return ProductPublicOut(
        id=product.id,
        name=product.name,
        brand=product.brand,
        rating_avg=product.rating_avg,
        rating_count=product.rating_count,
        variants=variants[product.id],
        category=CategoryOut(slug=row.slug, name=row.category_name),
        description=product.description,
        attributes=product.attributes,
    )


@router.get("/{product_id}/images")
async def get_product_images(
    product_id: ProductId, user: CurrentUser, db: Session
) -> ImagesOut:
    store = await store_id(db)
    images = None if store is None else await product_images(db, store, product_id)
    if images is None:
        raise _not_found()
    return images
