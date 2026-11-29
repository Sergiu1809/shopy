"""Admin reindex and index status under /admin (GH-15, PLAN.md points 1-19).

HTTP tests with PATTERN-015: the app through httpx + ASGITransport, the rolled-back
`session`. Starting rows (stores, products, policies, chunks, outbox rows) are
inserted with SQLAlchemy Core through `session` and committed (a savepoint release),
as in test_admin_products and test_outbox_hooks. Outbox rows get an explicit
`enqueued_at`: every row of the one test transaction would otherwise share `now()`.

The 401 / 403 matrix is `test_admin_access.py` (unchanged); it enumerates
`app.routes`, so the three routes join it on their own (checked below).
The P2 done-when test with the worker is `test_admin_index_worker.py`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Category,
    KbChunk,
    Product,
    ReindexOutbox,
    Store,
    StorePolicy,
)
from tests.conftest import assert_error
from tests.stubs import stub_vector

UNKNOWN_ID = 9_000_000_000  # a valid bigint that no row has
PRODUCT_NOT_FOUND = "Product not found."
CAP_REACHED = "daily cost cap reached"
T0 = datetime(2026, 1, 1, tzinfo=UTC)

PAGE_KEYS = {"items", "total", "summary"}
ITEM_KEYS = {
    "product_id",
    "name",
    "current_version",
    "indexed_version",
    "up_to_date",
    "product",
    "reviews",
}
PRODUCT_BLOCK_KEYS = {"pending", "given_up", "last_error"}
REVIEWS_BLOCK_KEYS = {"chunks", "pending", "given_up", "last_error"}
SUMMARY_KEYS = {
    "products",
    "up_to_date",
    "outdated",
    "not_indexed",
    "pending_rows",
    "given_up_rows",
}

Json = dict[str, Any]


# --- fixtures and helpers -------------------------------------------------------


@dataclass(frozen=True)
class Catalog:
    store_id: int
    category_id: int


@pytest.fixture
async def catalog(session: AsyncSession) -> Catalog:
    store_id = await _insert_id(session, Store, name="Shopy", currency="RON")
    category_id = await _insert_id(
        session, Category, store_id=store_id, name="Îmbrăcăminte", slug="clothing"
    )
    await session.commit()
    return Catalog(store_id, category_id)


@pytest.fixture
async def admin(
    make_user: Callable[..., Any], auth_header: Callable[..., dict[str, str]]
) -> dict[str, str]:
    user = await make_user(email="admin@example.ro", role="admin")
    return auth_header(user)


async def _insert_id(session: AsyncSession, model: Any, **values: Any) -> int:
    result = await session.execute(insert(model).values(**values).returning(model.id))
    return int(result.scalar_one())


async def add_product(session: AsyncSession, catalog: Catalog, **values: Any) -> int:
    row = {
        "store_id": catalog.store_id,
        "category_id": catalog.category_id,
        "brand": "Nike",
        "name": "Hanorac",
        "description": "Hanorac cu glugă.",
        "attributes": {"material": "bumbac"},
        **values,
    }
    product_id = await _insert_id(session, Product, **row)
    await session.commit()
    return product_id


async def add_policy(
    session: AsyncSession, catalog: Catalog, kind: str = "shipping"
) -> int:
    policy_id = await _insert_id(
        session,
        StorePolicy,
        store_id=catalog.store_id,
        kind=kind,
        title="Livrare",
        body="Livrăm în 2-3 zile lucrătoare.",
    )
    await session.commit()
    return policy_id


async def add_chunk(
    session: AsyncSession,
    catalog: Catalog,
    source_type: str,
    source_id: int,
    *,
    version: int | None,
    chunk_index: int = 0,
) -> int:
    chunk_text = f"{source_type} {source_id} {chunk_index}"
    chunk_id = await _insert_id(
        session,
        KbChunk,
        store_id=catalog.store_id,
        source_type=source_type,
        source_id=source_id,
        chunk_index=chunk_index,
        text=chunk_text,
        embedding=stub_vector(chunk_text),
        source_version=version,
        content_hash=f"hash-{chunk_text}",
    )
    await session.commit()
    return chunk_id


async def add_row(
    session: AsyncSession,
    source_type: str,
    source_id: int,
    *,
    at: int = 0,
    attempts: int = 0,
    error: str | None = None,
    done: bool = False,
) -> int:
    """One outbox row enqueued `at` seconds after T0; done one second later."""
    enqueued_at = T0 + timedelta(seconds=at)
    row_id = await _insert_id(
        session,
        ReindexOutbox,
        source_type=source_type,
        source_id=source_id,
        reason="update",
        enqueued_at=enqueued_at,
        attempts=attempts,
        last_error=error,
        done_at=enqueued_at + timedelta(seconds=1) if done else None,
    )
    await session.commit()
    return row_id


async def last_outbox_id(session: AsyncSession) -> int:
    sql = text("SELECT coalesce(max(id), 0) FROM reindex_outbox")
    return int((await session.execute(sql)).scalar_one())


async def outbox_since(session: AsyncSession, after: int) -> list[tuple[Any, ...]]:
    """(source_type, source_id, reason, attempts, done) of every newer row, by id."""
    result = await session.execute(
        text(
            "SELECT source_type, source_id, reason, attempts, done_at IS NOT NULL"
            " FROM reindex_outbox WHERE id > :after ORDER BY id"
        ),
        {"after": after},
    )
    return [tuple(row) for row in result.all()]


async def product_state(session: AsyncSession, product_id: int) -> tuple[Any, ...]:
    sql = text("SELECT version, updated_at FROM products WHERE id = :id")
    return tuple((await session.execute(sql, {"id": product_id})).one())


def ok(response: Response, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def field_names(error: Json) -> list[str]:
    return [item["field"] for item in error["fields"]]


async def index_status(
    client: AsyncClient, admin: dict[str, str], query: str = ""
) -> Json:
    body = ok(await client.get(f"/admin/index-status{query}", headers=admin))
    assert isinstance(body, dict)
    return body


def item_of(body: Json, product_id: int) -> Json:
    found = [item for item in body["items"] if item["product_id"] == product_id]
    assert len(found) == 1, body
    item = found[0]
    assert isinstance(item, dict)
    return item


# --- 1, 2: the routes exist and are admin-only ------------------------------------


def test_index_routes_are_in_the_admin_matrix() -> None:
    """test_admin_access.py runs 401 / 403 / require_admin over ADMIN_ROUTES."""
    from tests.test_admin_access import ADMIN_ROUTES

    assert ("POST", "/admin/reindex") in ADMIN_ROUTES
    assert ("POST", "/admin/products/1/reindex") in ADMIN_ROUTES
    assert ("GET", "/admin/index-status") in ADMIN_ROUTES


def test_admin_matrix_includes_the_product_routes() -> None:
    """Defect reproduction (found by GH-15): the matrix must see the GH-6 routes.

    FastAPI 0.163 keeps an included router as one `_IncludedRouter` entry in
    `app.routes`, so `admin_routes()` in test_admin_access.py finds only the probe
    and brief test 15 runs over no real admin route. The index routes rely on that
    matrix (point 1); the fix is in test_admin_access.py and needs the user's OK.
    """
    from tests.test_admin_access import ADMIN_ROUTES

    assert ("GET", "/admin/products") in ADMIN_ROUTES
    assert ("PATCH", "/admin/products/1/variants/1") in ADMIN_ROUTES


async def test_openapi_lists_the_index_routes(client: AsyncClient) -> None:
    spec = ok(await client.get("/openapi.json"))

    assert set(spec["paths"].get("/admin/reindex", {})) == {"post"}
    assert set(spec["paths"].get("/admin/index-status", {})) == {"get"}


# --- 3-6: POST /admin/reindex --------------------------------------------------------


async def test_full_reindex_enqueues_every_source(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    products = [await add_product(session, catalog, name=f"P{n}") for n in range(3)]
    policies = [
        await add_policy(session, catalog, kind) for kind in ("shipping", "returns")
    ]
    before = await last_outbox_id(session)

    response = await client.post("/admin/reindex", headers=admin)

    assert response.status_code == 202, response.text
    assert response.json() == {"enqueued": 8}
    expected = (
        [("product", p, "full", 0, False) for p in products]
        + [("reviews", p, "full", 0, False) for p in products]
        + [("policy", p, "full", 0, False) for p in policies]
    )
    assert sorted(await outbox_since(session, before)) == sorted(expected)


async def test_full_reindex_repeats(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    products = [await add_product(session, catalog, name=f"P{n}") for n in range(3)]
    policies = [
        await add_policy(session, catalog, kind) for kind in ("shipping", "returns")
    ]
    before = await last_outbox_id(session)

    first = await client.post("/admin/reindex", headers=admin)
    second = await client.post("/admin/reindex", headers=admin)

    for response in (first, second):
        assert response.status_code == 202, response.text
        assert response.json() == {"enqueued": 8}
    once = (
        [("product", p, "full", 0, False) for p in products]
        + [("reviews", p, "full", 0, False) for p in products]
        + [("policy", p, "full", 0, False) for p in policies]
    )
    assert sorted(await outbox_since(session, before)) == sorted(once * 2)


async def test_full_reindex_of_nothing(
    client: AsyncClient, session: AsyncSession, admin: dict[str, str]
) -> None:
    assert (await session.execute(text("SELECT count(*) FROM products"))).scalar() == 0
    before = await last_outbox_id(session)

    response = await client.post("/admin/reindex", headers=admin)

    assert response.status_code == 202, response.text
    assert response.json() == {"enqueued": 0}
    assert await outbox_since(session, before) == []


@pytest.mark.parametrize("route", ["all", "product"])
@pytest.mark.parametrize("body", ["json", "not-json"])
async def test_reindex_ignores_a_body(
    client: AsyncClient,
    session: AsyncSession,
    catalog: Catalog,
    admin: dict[str, str],
    route: str,
    body: str,
) -> None:
    """N5: no body parameter; whatever is sent is never read."""
    product = await add_product(session, catalog)
    before = await last_outbox_id(session)
    path = "/admin/reindex" if route == "all" else f"/admin/products/{product}/reindex"
    sent: Json = (
        {"json": {"x": 1}}
        if body == "json"
        else {
            "content": b"not json",
            "headers": {**admin, "Content-Type": "application/json"},
        }
    )

    response = await client.post(path, **{"headers": admin, **sent})

    assert response.status_code == 202, response.text
    assert response.json() == {"enqueued": 2}
    assert sorted(await outbox_since(session, before)) == [
        ("product", product, "full", 0, False),
        ("reviews", product, "full", 0, False),
    ]


# --- 7-9: POST /admin/products/{id}/reindex -------------------------------------------


async def test_product_reindex_enqueues_product_and_reviews(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    product = await add_product(session, catalog, version=4)
    await add_product(session, catalog, name="Altul")
    await add_policy(session, catalog)
    state_before = await product_state(session, product)
    before = await last_outbox_id(session)

    response = await client.post(f"/admin/products/{product}/reindex", headers=admin)

    assert response.status_code == 202, response.text
    assert response.json() == {"enqueued": 2}
    assert sorted(await outbox_since(session, before)) == [
        ("product", product, "full", 0, False),
        ("reviews", product, "full", 0, False),
    ]
    session.expire_all()
    assert await product_state(session, product) == state_before
    assert state_before[0] == 4


async def test_product_reindex_unknown_is_404(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    await add_product(session, catalog)
    before = await last_outbox_id(session)

    response = await client.post(f"/admin/products/{UNKNOWN_ID}/reindex", headers=admin)

    error = assert_error(response, 404, "not_found")
    assert error["message"] == PRODUCT_NOT_FOUND
    assert str(UNKNOWN_ID) not in response.text
    assert await outbox_since(session, before) == []


@pytest.mark.parametrize("bad_id", ["0", "-1", str(2**63), "abc"])
async def test_product_reindex_bad_id_is_422(
    client: AsyncClient,
    session: AsyncSession,
    catalog: Catalog,
    admin: dict[str, str],
    bad_id: str,
) -> None:
    await add_product(session, catalog)
    before = await last_outbox_id(session)

    response = await client.post(f"/admin/products/{bad_id}/reindex", headers=admin)

    assert_error(response, 422, "validation_error", fields=True)
    assert await outbox_since(session, before) == []


# --- 10-13: GET /admin/index-status: shape, versions, paging, summary --------------


async def test_index_status_shape(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    product = await add_product(session, catalog, name="Hanorac Nike Club")

    body = await index_status(client, admin)

    assert set(body) == PAGE_KEYS
    assert body["total"] == 1
    assert set(body["summary"]) == SUMMARY_KEYS
    [item] = body["items"]
    assert set(item) == ITEM_KEYS
    assert set(item["product"]) == PRODUCT_BLOCK_KEYS
    assert set(item["reviews"]) == REVIEWS_BLOCK_KEYS
    assert item == {
        "product_id": product,
        "name": "Hanorac Nike Club",
        "current_version": 1,
        "indexed_version": None,
        "up_to_date": False,
        "product": {"pending": 0, "given_up": 0, "last_error": None},
        "reviews": {"chunks": 0, "pending": 0, "given_up": 0, "last_error": None},
    }
    assert body["summary"] == {
        "products": 1,
        "up_to_date": 0,
        "outdated": 0,
        "not_indexed": 1,
        "pending_rows": 0,
        "given_up_rows": 0,
    }


async def test_versions_and_up_to_date(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    current = await add_product(session, catalog, name="Curent", version=3)
    outdated = await add_product(session, catalog, name="Vechi", version=2)
    never = await add_product(session, catalog, name="Nou", version=1)
    await add_chunk(session, catalog, "product", current, version=3)
    await add_chunk(session, catalog, "product", outdated, version=1)
    # Not a product chunk: a reviews chunk and a policy chunk with the same source id
    # and a matching version never count as the product being indexed (A6, A7).
    await add_chunk(session, catalog, "reviews", never, version=None)
    await add_chunk(session, catalog, "policy", never, version=1)

    body = await index_status(client, admin)

    assert [item["product_id"] for item in body["items"]] == [current, outdated, never]
    first, second, third = (item_of(body, p) for p in (current, outdated, never))
    assert (first["current_version"], first["indexed_version"]) == (3, 3)
    assert first["up_to_date"] is True
    assert (second["current_version"], second["indexed_version"]) == (2, 1)
    assert second["up_to_date"] is False
    assert (third["current_version"], third["indexed_version"]) == (1, None)
    assert third["up_to_date"] is False


async def test_index_status_pages_by_id(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    ids = [await add_product(session, catalog, name=f"P{n}") for n in range(3)]

    body = await index_status(client, admin, "?limit=2&offset=1")

    assert body["total"] == 3
    assert [item["product_id"] for item in body["items"]] == ids[1:]
    assert [item["name"] for item in body["items"]] == ["P1", "P2"]


async def test_index_status_default_limit_is_50(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    rows = [
        {
            "store_id": catalog.store_id,
            "category_id": catalog.category_id,
            "brand": "B",
            "name": f"P{n}",
            "description": "D",
            "attributes": {},
        }
        for n in range(51)
    ]
    await session.execute(insert(Product), rows)
    await session.commit()
    first_ids = list(
        (await session.execute(select(Product.id).order_by(Product.id).limit(50)))
        .scalars()
        .all()
    )

    body = await index_status(client, admin)
    hundred = await index_status(client, admin, "?limit=100")

    assert body["total"] == 51
    assert [item["product_id"] for item in body["items"]] == first_ids
    assert len(hundred["items"]) == 51


async def test_index_status_past_the_end(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    await add_product(session, catalog)
    await add_product(session, catalog, name="Altul")

    body = await index_status(client, admin, "?offset=10")

    assert body["items"] == []
    assert body["total"] == 2
    assert body["summary"]["products"] == 2
    assert body["summary"]["not_indexed"] == 2


@pytest.mark.parametrize(
    "query", ["limit=0", "limit=101", "offset=-1", "limit=abc", f"offset={2**63}"]
)
async def test_index_status_bad_paging_is_422(
    client: AsyncClient, catalog: Catalog, admin: dict[str, str], query: str
) -> None:
    response = await client.get(f"/admin/index-status?{query}", headers=admin)

    error = assert_error(response, 422, "validation_error", fields=True)
    assert field_names(error) == [f"query.{query.split('=')[0]}"]


async def test_summary_is_over_every_product(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    current = await add_product(session, catalog, name="Curent", version=2)
    outdated = await add_product(session, catalog, name="Vechi", version=5)
    await add_product(session, catalog, name="Nou")
    await add_chunk(session, catalog, "product", current, version=2)
    await add_chunk(session, catalog, "product", outdated, version=4)

    body = await index_status(client, admin, "?limit=1")

    assert [item["product_id"] for item in body["items"]] == [current]
    assert body["total"] == 3
    assert body["summary"] == {
        "products": 3,
        "up_to_date": 1,
        "outdated": 1,
        "not_indexed": 1,
        "pending_rows": 0,
        "given_up_rows": 0,
    }


# --- 14-16: row states, the given-up rule, last_error ------------------------------


async def test_row_states(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    """Pending: not done, attempts < 5 (a blocked row too). Given up: attempts >= 5.

    The done row is the oldest, so it cancels no given-up row (point 15).
    """
    product = await add_product(session, catalog)
    await add_row(session, "product", product, at=0, attempts=2, done=True)
    await add_row(session, "product", product, at=1)  # fresh
    await add_row(session, "product", product, at=2, error=CAP_REACHED)  # blocked
    await add_row(session, "product", product, at=3, attempts=4, error="timeout")
    await add_row(session, "product", product, at=4, attempts=5, error="timeout")
    await add_row(session, "product", product, at=5, attempts=7, error="timeout")

    body = await index_status(client, admin)

    item = item_of(body, product)
    assert (item["product"]["pending"], item["product"]["given_up"]) == (3, 2)
    assert (item["reviews"]["pending"], item["reviews"]["given_up"]) == (0, 0)
    assert body["summary"]["pending_rows"] == 3
    assert body["summary"]["given_up_rows"] == 2


@dataclass(frozen=True)
class Other:
    """A row added next to the given-up target row (product P, at=10, attempts 5)."""

    source: str  # "product" (P), "reviews" (P's reviews) or "other" (product Q)
    at: int
    attempts: int = 0
    done: bool = False
    first: bool = False  # inserted before the target, so its id is lower


GIVEN_UP_CASES = {
    "alone": ([], 1),
    "later row finished": ([Other("product", 20, done=True)], 0),
    "earlier row finished": ([Other("product", 0, done=True)], 1),
    "later row only pending": ([Other("product", 20, attempts=1)], 1),
    "later row given up too": ([Other("product", 20, attempts=5)], 2),
    "later reviews row finished": ([Other("reviews", 20, done=True)], 1),
    "later row of another product finished": ([Other("other", 20, done=True)], 1),
    "later by time with a lower id finished": (
        [Other("product", 20, done=True, first=True)],
        0,
    ),
    "same time, higher id finished": ([Other("product", 10, done=True)], 0),
    "same time, lower id finished": (
        [Other("product", 10, done=True, first=True)],
        1,
    ),
}


@pytest.mark.parametrize(
    ("others", "given_up"), list(GIVEN_UP_CASES.values()), ids=list(GIVEN_UP_CASES)
)
async def test_given_up_only_while_no_later_row_finished(
    client: AsyncClient,
    session: AsyncSession,
    catalog: Catalog,
    admin: dict[str, str],
    others: list[Other],
    given_up: int,
) -> None:
    product = await add_product(session, catalog)
    other_product = await add_product(session, catalog, name="Altul")

    async def add(other: Other) -> None:
        source_type = "reviews" if other.source == "reviews" else "product"
        source_id = other_product if other.source == "other" else product
        await add_row(
            session,
            source_type,
            source_id,
            at=other.at,
            attempts=other.attempts,
            done=other.done,
        )

    for other in others:
        if other.first:
            await add(other)
    await add_row(session, "product", product, at=10, attempts=5, error="timeout")
    for other in others:
        if not other.first:
            await add(other)

    body = await index_status(client, admin)

    item = item_of(body, product)
    assert item["product"]["given_up"] == given_up
    assert body["summary"]["given_up_rows"] == given_up
    pending = sum(1 for o in others if not o.done and o.attempts < 5)
    assert item["product"]["pending"] == pending
    assert body["summary"]["pending_rows"] == pending


@dataclass(frozen=True)
class Row:
    """One row of product P's product source, inserted in list order."""

    at: int
    attempts: int = 0
    error: str | None = None
    done: bool = False


LAST_ERROR_CASES: dict[str, tuple[list[Row], str | None]] = {
    "no rows": ([], None),
    "every row done": (
        [Row(0, attempts=2, error="timeout", done=True), Row(5, done=True)],
        None,
    ),
    "newer pending over older given up": (
        [Row(0, attempts=5, error="gave up"), Row(10, attempts=1, error="timeout")],
        "timeout",
    ),
    "newer given up over older pending": (
        [Row(0, attempts=1, error="timeout"), Row(10, attempts=5, error="gave up")],
        "gave up",
    ),
    "newest by enqueued_at, not by id": (
        [Row(10, attempts=1, error="newer"), Row(0, attempts=1, error="older")],
        "newer",
    ),
    "same enqueued_at: the higher id": (
        [Row(10, attempts=1, error="first"), Row(10, attempts=1, error="second")],
        "second",
    ),
    "the newest row has not failed yet": (
        [Row(0, attempts=2, error="timeout"), Row(10)],
        None,
    ),
    "a row blocked by the cap": ([Row(0, error=CAP_REACHED)], CAP_REACHED),
    "a given-up row with a later finished row (A2)": (
        [Row(0, attempts=5, error="gave up"), Row(10, done=True)],
        None,
    ),
    "a superseded given-up row is skipped (A2)": (
        [
            Row(0, attempts=1, error="timeout"),
            Row(5, attempts=5, error="gave up"),
            Row(10, done=True),
        ],
        "timeout",
    ),
    "a pending row older than a finished row still shows": (
        [Row(0, attempts=1, error="timeout"), Row(10, done=True)],
        "timeout",
    ),
}


@pytest.mark.parametrize(
    ("rows", "expected"), list(LAST_ERROR_CASES.values()), ids=list(LAST_ERROR_CASES)
)
async def test_last_error_is_from_the_newest_row_not_done(
    client: AsyncClient,
    session: AsyncSession,
    catalog: Catalog,
    admin: dict[str, str],
    rows: list[Row],
    expected: str | None,
) -> None:
    product = await add_product(session, catalog)
    for row in rows:
        await add_row(
            session,
            "product",
            product,
            at=row.at,
            attempts=row.attempts,
            error=row.error,
            done=row.done,
        )

    body = await index_status(client, admin)

    item = item_of(body, product)
    assert item["product"]["last_error"] == expected
    assert item["reviews"]["last_error"] is None


# --- 17-19: reviews, policies and deleted products, verbatim errors ---------------


async def test_reviews_block(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    product = await add_product(session, catalog)
    other = await add_product(session, catalog, name="Altul")
    await add_chunk(session, catalog, "product", product, version=1)
    await add_chunk(session, catalog, "reviews", product, version=None)
    await add_chunk(session, catalog, "reviews", product, version=None, chunk_index=1)
    await add_chunk(session, catalog, "reviews", other, version=None)
    await add_row(session, "product", product, at=0, attempts=5, error="product down")
    await add_row(session, "reviews", product, at=1, attempts=1, error="reviews down")
    await add_row(session, "reviews", product, at=2)

    body = await index_status(client, admin)

    item = item_of(body, product)
    assert item["product"] == {
        "pending": 0,
        "given_up": 1,
        "last_error": "product down",
    }
    assert item["reviews"] == {
        "chunks": 2,
        "pending": 2,
        "given_up": 0,
        "last_error": None,  # the newest reviews row has not failed yet
    }
    assert item_of(body, other)["reviews"]["chunks"] == 1
    assert body["summary"]["pending_rows"] == 2
    assert body["summary"]["given_up_rows"] == 1


async def test_policies_and_deleted_products_only_in_summary(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    product = await add_product(session, catalog)
    policy = await add_policy(session, catalog)
    await add_row(session, "policy", policy, at=0, error=CAP_REACHED)  # pending
    await add_row(session, "policy", policy, at=1, attempts=5)  # given up
    await add_row(session, "product", UNKNOWN_ID, at=2, attempts=6)  # given up
    await add_row(session, "reviews", UNKNOWN_ID, at=3, attempts=1)  # pending
    # Same rule as for products: a later finished row cancels a given-up one.
    other_policy = await add_policy(session, catalog, "returns")
    await add_row(session, "policy", other_policy, at=4, attempts=5)
    await add_row(session, "policy", other_policy, at=5, done=True)

    body = await index_status(client, admin)

    assert [item["product_id"] for item in body["items"]] == [product]
    item = item_of(body, product)
    assert item["product"] == {"pending": 0, "given_up": 0, "last_error": None}
    assert body["total"] == 1
    assert body["summary"]["products"] == 1
    assert body["summary"]["pending_rows"] == 2
    assert body["summary"]["given_up_rows"] == 2


async def test_last_error_is_verbatim(
    client: AsyncClient, session: AsyncSession, catalog: Catalog, admin: dict[str, str]
) -> None:
    head = "Provider said: \"bad\" <script>alert('x')</script> & more\n"
    error = (head + "e" * 500)[:500]
    product = await add_product(session, catalog)
    await add_row(session, "product", product, attempts=1, error=error)

    body = await index_status(client, admin)

    shown = item_of(body, product)["product"]["last_error"]
    assert shown == error
    assert len(shown) == 500
