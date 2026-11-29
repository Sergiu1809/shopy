"""`GET`/`PUT /me/preferences` (GH-20 N14, N15, A18; C-001, PATTERN-006, PATTERN-007,
PATTERN-015) and brief test 16 for preferences.

The caller is always the signed-in user (`CurrentUser`): no route takes a user id.
API tests run on the rolled-back `session` through `AsyncClient` + `ASGITransport`;
rows are checked with plain SQL in the same session.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from tests.conftest import assert_error

URL = "/me/preferences"
EMPTY: dict[str, Any] = {"sizes": {}, "preferred_brands": []}
BODY = {
    "sizes": {"clothing": "M", "home": "Mare"},
    "preferred_brands": ["Nike", "Nivea"],
}


async def stored(session: AsyncSession, user_id: int) -> Any:
    result = await session.execute(
        text(
            "SELECT sizes, preferred_brands FROM user_preferences WHERE user_id = :id"
        ),
        {"id": user_id},
    )
    row = result.one_or_none()
    return None if row is None else (row.sizes, list(row.preferred_brands))


async def insert_preferences(
    session: AsyncSession, user_id: int, sizes: dict[str, str], brands: list[str]
) -> None:
    await session.execute(
        text(
            "INSERT INTO user_preferences (user_id, sizes, preferred_brands)"
            " VALUES (:id, CAST(:sizes AS jsonb), :brands)"
        ),
        {"id": user_id, "sizes": json.dumps(sizes), "brands": brands},
    )


# --- GET ------------------------------------------------------------------------------


async def test_get_without_a_row_returns_defaults(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()

    response = await client.get(URL, headers=auth_header(user))

    assert response.status_code == 200, response.text
    assert response.json() == EMPTY
    assert await stored(session, user.id) is None  # GET never writes


async def test_get_returns_the_saved_row(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    await insert_preferences(session, user.id, {"clothing": "L"}, ["Adidas"])

    response = await client.get(URL, headers=auth_header(user))

    assert response.status_code == 200, response.text
    assert response.json() == {
        "sizes": {"clothing": "L"},
        "preferred_brands": ["Adidas"],
    }


# --- PUT ------------------------------------------------------------------------------


async def test_put_creates_and_returns_the_saved_object(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()

    response = await client.put(URL, json=BODY, headers=auth_header(user))

    assert response.status_code == 200, response.text
    assert response.json() == BODY
    assert await stored(session, user.id) == (BODY["sizes"], BODY["preferred_brands"])
    again = await client.get(URL, headers=auth_header(user))
    assert again.json() == BODY


async def test_second_put_replaces_everything(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    await client.put(URL, json=BODY, headers=auth_header(user))

    response = await client.put(
        URL,
        json={
            "sizes": {"cosmetics-and-personal-care": "250 ml"},
            "preferred_brands": [],
        },
        headers=auth_header(user),
    )

    assert response.status_code == 200, response.text
    expected = {
        "sizes": {"cosmetics-and-personal-care": "250 ml"},
        "preferred_brands": [],
    }
    assert response.json() == expected
    assert await stored(session, user.id) == (expected["sizes"], [])
    count = (
        await session.execute(
            text("SELECT count(*) FROM user_preferences WHERE user_id = :id"),
            {"id": user.id},
        )
    ).scalar_one()
    assert count == 1


async def test_put_empty_clears(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    await insert_preferences(session, user.id, {"clothing": "S"}, ["Nike"])

    response = await client.put(URL, json=EMPTY, headers=auth_header(user))

    assert response.status_code == 200, response.text
    assert response.json() == EMPTY
    assert await stored(session, user.id) == ({}, [])


async def test_put_strips_whitespace_and_keeps_brands_as_sent(
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()

    response = await client.put(
        URL,
        json={
            "sizes": {"clothing": "  W32 L32 "},
            "preferred_brands": [" Nike ", "Nike", "L'Oréal"],
        },
        headers=auth_header(user),
    )

    assert response.status_code == 200, response.text
    # Stripped; no dedupe, no catalog check (A18).
    assert response.json() == {
        "sizes": {"clothing": "W32 L32"},
        "preferred_brands": ["Nike", "Nike", "L'Oréal"],
    }


async def test_put_accepts_the_limits(
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    body = {
        "sizes": {
            "clothing": "x" * 50,
            "laundry-and-cleaning": "1",
            "cosmetics-and-personal-care": "2",
            "small-electronics": "3",
            "home": "4",
        },
        "preferred_brands": [f"{i:02d}" + "b" * 98 for i in range(20)],
    }

    response = await client.put(URL, json=body, headers=auth_header(user))

    assert response.status_code == 200, response.text
    assert response.json() == body


@pytest.mark.parametrize("role", ["customer", "admin"])
async def test_any_signed_in_role(
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
    role: str,
) -> None:
    user = await make_user(role=role)

    put = await client.put(URL, json=BODY, headers=auth_header(user))
    get = await client.get(URL, headers=auth_header(user))

    assert (put.status_code, get.status_code) == (200, 200)
    assert get.json() == BODY


@pytest.mark.parametrize("method", ["GET", "PUT"])
async def test_401_without_a_token(client: AsyncClient, method: str) -> None:
    response = await client.request(method, URL, json=BODY if method == "PUT" else None)

    assert_error(response, 401, "unauthorized")


@pytest.mark.parametrize(
    "body",
    [
        {"sizes": {"shoes": "42"}, "preferred_brands": []},
        {"sizes": {"Clothing": "M"}, "preferred_brands": []},
        {"sizes": {"clothing": ""}, "preferred_brands": []},
        {"sizes": {"clothing": "   "}, "preferred_brands": []},
        {"sizes": {"clothing": "x" * 51}, "preferred_brands": []},
        {"sizes": {"clothing": 42}, "preferred_brands": []},
        {"sizes": {"clothing": None}, "preferred_brands": []},
        {"sizes": ["clothing"], "preferred_brands": []},
        {"sizes": {}, "preferred_brands": [f"B{i}" for i in range(21)]},
        {"sizes": {}, "preferred_brands": ["b" * 101]},
        {"sizes": {}, "preferred_brands": [""]},
        {"sizes": {}, "preferred_brands": [5]},
        {"sizes": {}, "preferred_brands": "Nike"},
        {"sizes": {}, "preferred_brands": [], "user_id": 2},
        {"sizes": {}, "preferred_brands": [], "extra": True},
        {"sizes": {}},
        {"preferred_brands": []},
        {},
    ],
    ids=[
        "unknown-category",
        "category-case",
        "empty-size",
        "blank-size",
        "size-51",
        "size-number",
        "size-null",
        "sizes-list",
        "21-brands",
        "brand-101",
        "empty-brand",
        "brand-number",
        "brands-string",
        "user-id",
        "extra-field",
        "no-brands",
        "no-sizes",
        "empty-body",
    ],
)
async def test_put_rejects(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
    body: dict[str, Any],
) -> None:
    user = await make_user()
    await insert_preferences(session, user.id, {"clothing": "S"}, ["Nike"])

    response = await client.put(URL, json=body, headers=auth_header(user))

    assert_error(response, 422, "validation_error", fields=True)
    assert await stored(session, user.id) == ({"clothing": "S"}, ["Nike"])


async def test_put_rejects_a_non_json_body(
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()

    response = await client.put(
        URL,
        content=b"sizes=clothing",
        headers={**auth_header(user), "Content-Type": "application/json"},
    )

    assert_error(response, 422, "validation_error", fields=True)


# --- brief test 16 for preferences (N15) ----------------------------------------------


async def test_16_get_returns_only_the_callers_data(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    a = await make_user("a@example.ro")
    b = await make_user("b@example.ro")
    await insert_preferences(session, b.id, {"clothing": "XL"}, ["Puma"])

    a_view = await client.get(URL, headers=auth_header(a))
    b_view = await client.get(URL, headers=auth_header(b))

    assert a_view.json() == EMPTY
    assert "Puma" not in a_view.text
    assert b_view.json() == {"sizes": {"clothing": "XL"}, "preferred_brands": ["Puma"]}


async def test_16_put_changes_only_the_callers_row(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    a = await make_user("a@example.ro")
    b = await make_user("b@example.ro")
    await insert_preferences(session, b.id, {"clothing": "XL"}, ["Puma"])

    response = await client.put(URL, json=BODY, headers=auth_header(a))

    assert response.status_code == 200, response.text
    assert await stored(session, a.id) == (BODY["sizes"], BODY["preferred_brands"])
    assert await stored(session, b.id) == ({"clothing": "XL"}, ["Puma"])


async def test_16_a_user_id_in_the_query_is_ignored(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    a = await make_user("a@example.ro")
    b = await make_user("b@example.ro")
    await insert_preferences(session, b.id, {"clothing": "XL"}, ["Puma"])

    get = await client.get(URL, params={"user_id": b.id}, headers=auth_header(a))
    put = await client.put(
        URL, params={"user_id": b.id}, json=BODY, headers=auth_header(a)
    )

    assert get.json() == EMPTY
    assert put.status_code == 200, put.text
    assert await stored(session, b.id) == ({"clothing": "XL"}, ["Puma"])
    assert await stored(session, a.id) == (BODY["sizes"], BODY["preferred_brands"])


def test_16_no_preferences_route_takes_a_user_id() -> None:
    paths = app.openapi()["paths"]
    operations = paths[URL]

    assert set(operations) == {"get", "put"}
    for method, operation in operations.items():
        assert operation.get("parameters", []) == [], method
    assert not any(path.startswith(URL) and path != URL for path in paths), (
        "a sub-path could take an id"
    )
    body_ref = operations["put"]["requestBody"]["content"]["application/json"][
        "schema"
    ]["$ref"]
    body = app.openapi()["components"]["schemas"][body_ref.rsplit("/", 1)[-1]]
    assert set(body["properties"]) == {"sizes", "preferred_brands"}
    assert body.get("additionalProperties") is False
