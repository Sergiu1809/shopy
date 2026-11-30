"""`/me/addresses` (GH-33 A2, A3; C-001, PATTERN-006, PATTERN-007) and brief tests
16 and 17 for addresses.

The caller is always the signed-in user; another user's address id is a 404, never
a 403 (nothing about other users leaks). The first address is the default; the
default changes only through `POST /me/addresses/{id}/default`; deleting the
default promotes the remaining address with the lowest id.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import assert_error

URL = "/me/addresses"
BODY: dict[str, Any] = {
    "label": "Acasă",
    "full_name": "Elena Dobre",
    "phone": "0700 000 001",
    "street": "Strada Teilor nr. 14, ap. 5",
    "city": "Cluj-Napoca",
    "county": "Cluj",
    "postal_code": "400123",
}
OUT_KEYS = set(BODY) | {"id", "is_default"}


async def defaults(session: AsyncSession, user_id: int) -> list[tuple[int, bool]]:
    rows = await session.execute(
        text("SELECT id, is_default FROM addresses WHERE user_id = :u ORDER BY id"),
        {"u": user_id},
    )
    return [(r.id, r.is_default) for r in rows]


async def add(client: AsyncClient, headers: dict[str, str], **values: Any) -> Any:
    response = await client.post(URL, json={**BODY, **values}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_requires_a_token(client: AsyncClient) -> None:
    assert_error(await client.get(URL), 401, "unauthorized")
    assert_error(await client.post(URL, json=BODY), 401, "unauthorized")


async def test_create_first_is_default_and_list(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    headers = auth_header(user)

    first = await add(client, headers)
    second = await add(client, headers, label=None, city="Turda")

    assert set(first) == OUT_KEYS
    assert first["is_default"] is True
    assert second["is_default"] is False
    assert second["label"] is None
    listed = (await client.get(URL, headers=headers)).json()
    assert [a["id"] for a in listed] == [first["id"], second["id"]]
    assert await defaults(session, user.id) == [
        (first["id"], True),
        (second["id"], False),
    ]


async def test_values_are_stripped(
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    headers = auth_header(await make_user())
    created = await add(client, headers, city="  Cluj-Napoca  ")
    assert created["city"] == "Cluj-Napoca"


async def test_patch_changes_only_given_fields(
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    headers = auth_header(await make_user())
    created = await add(client, headers)

    response = await client.patch(
        f"{URL}/{created['id']}", json={"street": "Strada Nouă 1"}, headers=headers
    )

    assert response.status_code == 200, response.text
    assert response.json() == {**created, "street": "Strada Nouă 1"}


async def test_patch_cannot_set_default(
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    headers = auth_header(await make_user())
    await add(client, headers)
    second = await add(client, headers)

    response = await client.patch(
        f"{URL}/{second['id']}", json={"is_default": True}, headers=headers
    )

    assert_error(response, 422, "validation_error", fields=True)


async def test_set_default_moves_the_flag(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    headers = auth_header(user)
    first = await add(client, headers)
    second = await add(client, headers)

    response = await client.post(f"{URL}/{second['id']}/default", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["is_default"] is True
    assert await defaults(session, user.id) == [
        (first["id"], False),
        (second["id"], True),
    ]


async def test_delete_default_promotes_lowest_id(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    headers = auth_header(user)
    first = await add(client, headers)
    second = await add(client, headers)
    third = await add(client, headers)

    response = await client.delete(f"{URL}/{first['id']}", headers=headers)

    assert response.status_code == 204, response.text
    assert await defaults(session, user.id) == [
        (second["id"], True),
        (third["id"], False),
    ]


async def test_delete_other_keeps_default(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    headers = auth_header(user)
    first = await add(client, headers)
    second = await add(client, headers)

    assert (
        await client.delete(f"{URL}/{second['id']}", headers=headers)
    ).status_code == 204
    assert await defaults(session, user.id) == [(first["id"], True)]


async def test_delete_last_leaves_none(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()
    headers = auth_header(user)
    only = await add(client, headers)

    assert (
        await client.delete(f"{URL}/{only['id']}", headers=headers)
    ).status_code == 204
    assert await defaults(session, user.id) == []


# --- test 16: another customer's addresses ----------------------------------------


async def test_16_other_users_addresses_are_not_found(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    owner = await make_user("ana@example.ro")
    other = await make_user("ion@example.ro")
    owned = await add(client, auth_header(owner))
    headers = auth_header(other)
    path = f"{URL}/{owned['id']}"

    assert (await client.get(URL, headers=headers)).json() == []
    assert_error(
        await client.patch(path, json={"city": "Iași"}, headers=headers),
        404,
        "not_found",
    )
    assert_error(
        await client.post(f"{path}/default", headers=headers), 404, "not_found"
    )
    assert_error(await client.delete(path, headers=headers), 404, "not_found")
    assert await defaults(session, owner.id) == [(owned["id"], True)]
    row = await session.execute(
        text("SELECT city FROM addresses WHERE id = :id"), {"id": owned["id"]}
    )
    assert row.scalar_one() == BODY["city"]


# --- test 17: invalid input --------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"postal_code": "40012"},
        {"postal_code": "4001234"},
        {"postal_code": "40012a"},
        {"postal_code": 400123},
        {"full_name": ""},
        {"full_name": "   "},
        {"street": "x" * 201},
        {"phone": "0" * 31},
        {"label": "x" * 51},
        {"city": None},
        {"is_default": True},
        {"user_id": 1},
    ],
    ids=lambda c: next(iter(c)) + ":" + repr(next(iter(c.values())))[:12],
)
async def test_17_create_rejects_invalid_input(
    change: dict[str, Any],
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    user = await make_user()

    response = await client.post(
        URL, json={**BODY, **change}, headers=auth_header(user)
    )

    assert_error(response, 422, "validation_error", fields=True)
    assert await defaults(session, user.id) == []


@pytest.mark.parametrize("missing", sorted(set(BODY) - {"label"}))
async def test_17_create_requires_fields(
    missing: str,
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    body = {k: v for k, v in BODY.items() if k != missing}
    response = await client.post(URL, json=body, headers=auth_header(await make_user()))
    error = assert_error(response, 422, "validation_error", fields=True)
    assert [f["field"] for f in error["fields"]] == [missing]


@pytest.mark.parametrize(
    "change", [{"postal_code": "1"}, {"city": None}, {"phone": ""}]
)
async def test_17_patch_rejects_invalid_input(
    change: dict[str, Any],
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., dict[str, str]],
) -> None:
    headers = auth_header(await make_user())
    created = await add(client, headers)

    response = await client.patch(
        f"{URL}/{created['id']}", json=change, headers=headers
    )

    assert_error(response, 422, "validation_error", fields=True)
