"""`GET /products/{id}` and `GET /products/{id}/images` (GH-26 B6, B7, N13, A25;
C-001, PATTERN-007, Q-019).

Any signed-in role; the single store is the lowest `stores.id`; an unknown id or
another store's product is a 404 in the error envelope. The product is the card data
(`id, name, brand, rating_avg, rating_count, variants`) plus `category {slug,
name}`, `description`, `attributes`; images carry no URL or storage key.

HTTP tests with PATTERN-015: the app through httpx + ASGITransport and the
rolled-back `session`; rows are inserted with SQLAlchemy Core and committed (a
savepoint release, as `make_user` does).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category, Product, ProductImage, ProductVariant, Store
from tests.conftest import UserRow, assert_error

UNKNOWN_ID = 9_000_000_000
PRODUCT_KEYS = {
    "id",
    "name",
    "brand",
    "category",
    "description",
    "attributes",
    "rating_avg",
    "rating_count",
    "variants",
}


@dataclass(frozen=True)
class Rows:
    hoodie: int
    variant_m: int
    variant_s: int
    image_back: int
    image_front: int
    other_store_product: int
    lamp: int


async def _id(session: AsyncSession, model: Any, **values: Any) -> int:
    result = await session.execute(insert(model).values(**values).returning(model.id))
    return int(result.scalar_one())


@pytest.fixture
async def shop(session: AsyncSession) -> Rows:
    store = await _id(session, Store, name="Shopy", currency="RON")
    other_store = await _id(session, Store, name="Alt magazin", currency="RON")
    clothing = await _id(
        session, Category, store_id=store, name="Îmbrăcăminte", slug="clothing"
    )
    home = await _id(session, Category, store_id=store, name="Casă", slug="home")
    other_category = await _id(
        session, Category, store_id=other_store, name="Îmbrăcăminte", slug="clothing"
    )
    hoodie = await _id(
        session,
        Product,
        store_id=store,
        category_id=clothing,
        brand="Nike",
        name="Hanorac Nike",
        description="Hanorac cu glugă.",
        attributes={"material": "bumbac", "fit": "regular"},
        rating_avg=Decimal("4.30"),
        rating_count=12,
    )
    lamp = await _id(
        session,
        Product,
        store_id=store,
        category_id=home,
        brand="Philips",
        name="Lampă de birou",
        description="Lampă LED.",
        attributes={},
    )
    # Inserted in this order so that ids and the expected order differ.
    variant_m = await _id(
        session,
        ProductVariant,
        product_id=hoodie,
        sku="HAN-M",
        attributes={"size": "M"},
        price_minor=24999,
        stock=0,
    )
    variant_s = await _id(
        session,
        ProductVariant,
        product_id=hoodie,
        sku="HAN-S",
        attributes={"size": "S"},
        price_minor=26999,
        stock=5,
    )
    image_back = await _id(
        session,
        ProductImage,
        product_id=hoodie,
        storage_key="products/back-secret.jpg",
        alt_text="Spate",
        position=2,
    )
    image_front = await _id(
        session,
        ProductImage,
        product_id=hoodie,
        storage_key="products/front-secret.jpg",
        alt_text=None,
        position=1,
    )
    other = await _id(
        session,
        Product,
        store_id=other_store,
        category_id=other_category,
        brand="Nike",
        name="Hanorac Nike",
        description="Alt magazin.",
        attributes={},
    )
    await session.commit()
    return Rows(hoodie, variant_m, variant_s, image_back, image_front, other, lamp)


@pytest.fixture
async def customer_headers(
    make_user: Callable[..., Any], auth_header: Callable[[UserRow], dict[str, str]]
) -> dict[str, str]:
    return auth_header(await make_user())


@pytest.mark.parametrize("role", ["customer", "admin"])
async def test_get_product(
    client: AsyncClient,
    shop: Rows,
    make_user: Callable[..., Any],
    auth_header: Callable[[UserRow], dict[str, str]],
    role: str,
) -> None:
    user = await make_user(email=f"{role}@example.ro", role=role)

    response = await client.get(f"/products/{shop.hoodie}", headers=auth_header(user))

    assert response.status_code == 200, response.text
    assert response.json() == {
        "id": shop.hoodie,
        "name": "Hanorac Nike",
        "brand": "Nike",
        "category": {"slug": "clothing", "name": "Îmbrăcăminte"},
        "description": "Hanorac cu glugă.",
        "attributes": {"material": "bumbac", "fit": "regular"},
        "rating_avg": "4.30",
        "rating_count": 12,
        "variants": [
            {
                "id": shop.variant_m,
                "attributes": {"size": "M"},
                "price_minor": 24999,
                "stock": 0,
            },
            {
                "id": shop.variant_s,
                "attributes": {"size": "S"},
                "price_minor": 26999,
                "stock": 5,
            },
        ],
    }


async def test_get_product_without_rating_or_variants(
    client: AsyncClient, shop: Rows, customer_headers: dict[str, str]
) -> None:
    response = await client.get(f"/products/{shop.lamp}", headers=customer_headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == PRODUCT_KEYS
    assert body["rating_avg"] is None
    assert body["rating_count"] == 0
    assert body["variants"] == []
    assert body["category"] == {"slug": "home", "name": "Casă"}


@pytest.mark.parametrize("path", ["/products/{id}", "/products/{id}/images"])
async def test_without_a_token(client: AsyncClient, shop: Rows, path: str) -> None:
    response = await client.get(path.format(id=shop.hoodie))

    assert_error(response, 401, "unauthorized")


@pytest.mark.parametrize("path", ["/products/{id}", "/products/{id}/images"])
@pytest.mark.parametrize("which", ["unknown", "other_store"])
async def test_not_found(
    client: AsyncClient,
    shop: Rows,
    customer_headers: dict[str, str],
    path: str,
    which: str,
) -> None:
    product_id = UNKNOWN_ID if which == "unknown" else shop.other_store_product

    response = await client.get(path.format(id=product_id), headers=customer_headers)

    error = assert_error(response, 404, "not_found")
    assert error["message"] == "Product not found."


@pytest.mark.parametrize("path", ["/products/abc", "/products/0/images"])
async def test_invalid_id(
    client: AsyncClient, shop: Rows, customer_headers: dict[str, str], path: str
) -> None:
    response = await client.get(path, headers=customer_headers)

    assert_error(response, 422, "validation_error", fields=True)


async def test_images_by_position_without_url(
    client: AsyncClient, shop: Rows, customer_headers: dict[str, str]
) -> None:
    response = await client.get(
        f"/products/{shop.hoodie}/images", headers=customer_headers
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "product_id": shop.hoodie,
        "images": [
            {"id": shop.image_front, "alt_text": None, "position": 1},
            {"id": shop.image_back, "alt_text": "Spate", "position": 2},
        ],
    }
    assert "secret" not in response.text
    assert "storage_key" not in response.text


async def test_images_empty(
    client: AsyncClient, shop: Rows, customer_headers: dict[str, str]
) -> None:
    response = await client.get(
        f"/products/{shop.lamp}/images", headers=customer_headers
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"product_id": shop.lamp, "images": []}
