"""P2 done-when through the API and the worker (GH-15 point 20; brief §19, N6).

The worker opens its own transactions, so this test cannot use the rolled-back
`session`: it runs on a committed database of its own (`indexing_db`), and the app's
`get_session` yields sessions of the same sessionmaker the worker uses (A8). The admin
is inserted through that sessionmaker; the provider is the stub (PATTERN-012).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.tokens import create_access_token
from app.models import User
from tests.conftest import BASE_URL, DEFAULT_PASSWORD, password_hash_for
from tests.indexing_data import (
    ENV,
    chunks,
    enqueue_row,
    make_product,
    make_shop,
    make_variant,
)
from tests.stubs import StubEmbeddingProvider
from worker.process import IndexingConfig, Outcome, process_next

Sessionmaker = async_sessionmaker[AsyncSession]
Json = dict[str, Any]


@pytest.fixture
async def api(indexing_sessionmaker: Sessionmaker) -> AsyncIterator[AsyncClient]:
    """The real app with every request's session from `indexing_sessionmaker`."""
    from app.db import get_session
    from app.main import app

    async def _session() -> AsyncIterator[AsyncSession]:
        async with indexing_sessionmaker() as session:
            yield session

    app.dependency_overrides[get_session] = _session
    transport = ASGITransport(app=app, client=("203.0.113.1", 50000))
    try:
        async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_session, None)


async def admin_header(sm: Sessionmaker) -> dict[str, str]:
    async with sm() as session, session.begin():
        result = await session.execute(
            insert(User)
            .values(
                email="admin@example.ro",
                password_hash=password_hash_for(DEFAULT_PASSWORD),
                role="admin",
            )
            .returning(User.id)
        )
        user_id = int(result.scalar_one())
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def drain(sm: Sessionmaker, provider: StubEmbeddingProvider) -> None:
    """process_next until IDLE; every other outcome must be DONE."""
    config = IndexingConfig.from_env(ENV)
    outcomes = []
    for _ in range(100):
        outcome = await process_next(sm, provider, config)
        outcomes.append(outcome)
        if outcome is Outcome.IDLE:
            assert set(outcomes[:-1]) <= {Outcome.DONE}, outcomes
            return
    raise AssertionError(f"the outbox never drained: {outcomes[-5:]}")


async def status(client: AsyncClient, admin: dict[str, str]) -> Json:
    response = await client.get("/admin/index-status", headers=admin)
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body, dict)
    return body


def by_id(body: Json) -> dict[int, Json]:
    return {item["product_id"]: item for item in body["items"]}


async def test_editing_one_product_reindexes_only_it(
    api: AsyncClient, indexing_sessionmaker: Sessionmaker
) -> None:
    sm = indexing_sessionmaker
    shop = await make_shop(sm)
    products = []
    for name in ("Hanorac", "Geacă", "Tricou"):
        product = await make_product(sm, shop, name=name)
        await make_variant(sm, product, f"CLO-{product}-M")
        await enqueue_row(sm, "product", product, "create")
        products.append(product)
    a, b, c = products
    await drain(sm, StubEmbeddingProvider())
    admin = await admin_header(sm)

    indexed = await status(api, admin)

    assert all(item["up_to_date"] for item in indexed["items"])
    assert indexed["summary"]["up_to_date"] == 3
    assert indexed["summary"]["pending_rows"] == 0
    old_version = by_id(indexed)[a]["current_version"]
    others_before = {p: await chunks(sm, "product", p) for p in (b, c)}

    patched = await api.patch(
        f"/admin/products/{a}", headers=admin, json={"name": "Hanorac nou"}
    )
    assert patched.status_code == 200, patched.text

    edited = await status(api, admin)

    items = by_id(edited)
    assert items[a]["up_to_date"] is False
    assert items[a]["indexed_version"] == old_version
    assert items[a]["current_version"] == old_version + 1
    assert items[a]["product"]["pending"] == 1
    for other in (b, c):
        assert items[other]["up_to_date"] is True
        assert items[other]["product"]["pending"] == 0
    assert edited["summary"]["outdated"] == 1
    assert edited["summary"]["up_to_date"] == 2
    assert edited["summary"]["pending_rows"] == 1

    stub = StubEmbeddingProvider()
    await drain(sm, stub)

    assert len(stub.calls) == 1
    [[sent]] = stub.calls
    assert "Nume: Hanorac nou\n" in sent
    assert "Geacă" not in sent and "Tricou" not in sent
    rebuilt = await status(api, admin)
    assert all(item["up_to_date"] for item in rebuilt["items"])
    assert by_id(rebuilt)[a]["indexed_version"] == old_version + 1
    assert rebuilt["summary"]["up_to_date"] == 3
    assert rebuilt["summary"]["outdated"] == 0
    assert rebuilt["summary"]["pending_rows"] == 0
    for other in (b, c):
        after = await chunks(sm, "product", other)
        assert [(r.id, r.content_hash, r.source_version) for r in after] == [
            (r.id, r.content_hash, r.source_version) for r in others_before[other]
        ]
