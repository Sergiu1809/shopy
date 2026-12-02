"""`GET /images/{id}` and the seed images step (GH-53, Q-019, Q-001).

The storage is an in-memory fake through the `get_storage` override; the database
is the rolled-back test session (PATTERN-015).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category, Product, ProductImage, Store
from app.storage import get_storage
from seed.schema import CATALOG_PATH, USERS_PATH, load_catalog, load_users
from seed.seed import load, load_images
from tests.conftest import assert_error

SVG = b'<svg xmlns="http://www.w3.org/2000/svg"/>'


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    async def get(self, key: str) -> bytes | None:
        return self.objects.get(key)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = data


@pytest.fixture
def storage(api_app: FastAPI) -> Iterator[FakeStorage]:
    fake = FakeStorage()
    api_app.dependency_overrides[get_storage] = lambda: fake
    yield fake
    api_app.dependency_overrides.pop(get_storage, None)


async def _image(session: AsyncSession, store: int, key: str) -> int:
    category = (
        await session.execute(
            insert(Category)
            .values(store_id=store, name="C", slug=key.split("/")[-1].split(".")[0])
            .returning(Category.id)
        )
    ).scalar_one()
    product = (
        await session.execute(
            insert(Product)
            .values(
                store_id=store,
                category_id=category,
                brand="B",
                name="P",
                description="D",
                attributes={},
            )
            .returning(Product.id)
        )
    ).scalar_one()
    return int(
        (
            await session.execute(
                insert(ProductImage)
                .values(product_id=product, storage_key=key, alt_text="A", position=1)
                .returning(ProductImage.id)
            )
        ).scalar_one()
    )


async def _store(session: AsyncSession, name: str) -> int:
    return int(
        (
            await session.execute(
                insert(Store).values(name=name, currency="RON").returning(Store.id)
            )
        ).scalar_one()
    )


async def test_image_bytes_store_scoped(
    session: AsyncSession, client: AsyncClient, storage: FakeStorage
) -> None:
    store = await _store(session, "Shopy")
    other = await _store(session, "Alt")
    mine = await _image(session, store, "products/1/a.svg")
    theirs = await _image(session, other, "products/2/b.svg")
    missing_object = await _image(session, store, "products/1/gone.svg")
    await session.commit()
    storage.objects["products/1/a.svg"] = SVG
    storage.objects["products/2/b.svg"] = SVG

    response = await client.get(f"/images/{mine}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/svg+xml"
    assert "max-age" in response.headers["cache-control"]
    assert response.content == SVG

    for image_id in (theirs, missing_object, 9_000_000_000):
        assert_error(await client.get(f"/images/{image_id}"), 404, "not_found")


async def test_seed_images_idempotent(session: AsyncSession) -> None:
    catalog = load_catalog(CATALOG_PATH)
    passwords = {"admin": "test-only-Pw-1", "customer": "test-only-Pw-2"}
    await load(session, catalog, load_users(USERS_PATH), passwords)
    fake = FakeStorage()

    first = await load_images(session, catalog, fake)
    second = await load_images(session, catalog, fake)

    assert [o for _, o in first] == ["1 inserted", "1 inserted"]
    assert [o for _, o in second] == ["exists, skipped", "exists, skipped"]
    assert await session.scalar(select(func.count(ProductImage.id))) == 2
    assert len(fake.objects) == 2
    assert all(data.startswith(b"<svg") for data in fake.objects.values())
