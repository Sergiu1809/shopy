"""`GET` and `DELETE /me/passkeys` (GH-34; C-001, PATTERN-007) and brief test 16 for
passkeys.

The list never carries key material (no credential id, no public key). Another
user's passkey id is a 404, never a 403 (A6). Deleting the last passkey is allowed
(A4: the order-time check belongs to GH-36/37).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import assert_error
from tests.webauthn_soft import SoftAuthenticator

URL = "/me/passkeys"
ORIGIN = "https://app.test"


async def add_passkey(client: AsyncClient, headers: dict[str, str]) -> Any:
    options = await client.post("/webauthn/register/options", headers=headers)
    assert options.status_code == 200, options.text
    body = SoftAuthenticator().register(options.json(), origin=ORIGIN)
    response = await client.post(
        "/webauthn/register/verify", json=body, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def count(session: AsyncSession, user_id: int) -> int:
    result = await session.execute(
        text("SELECT count(*) FROM webauthn_credentials WHERE user_id = :u"),
        {"u": user_id},
    )
    return int(result.scalar_one())


async def test_requires_a_token(client: AsyncClient) -> None:
    assert_error(await client.get(URL), 401, "unauthorized")
    assert_error(await client.delete(f"{URL}/1"), 401, "unauthorized")


async def test_list_has_no_key_material(
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., Any],
) -> None:
    ana = await make_user(email="ana@example.ro")
    headers = auth_header(ana)
    assert (await client.get(URL, headers=headers)).json() == []
    first = await add_passkey(client, headers)
    second = await add_passkey(client, headers)

    response = await client.get(URL, headers=headers)
    assert response.status_code == 200
    listed = response.json()
    assert [p["id"] for p in listed] == [first["id"], second["id"]]
    for item in listed:
        assert set(item) == {"id", "transports", "created_at", "last_used_at"}


async def test_delete_own(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., Any],
) -> None:
    ana = await make_user(email="ana@example.ro")
    headers = auth_header(ana)
    passkey = await add_passkey(client, headers)

    response = await client.delete(f"{URL}/{passkey['id']}", headers=headers)
    assert response.status_code == 204
    assert response.content == b""
    assert await count(session, ana.id) == 0  # the last one too (A4)
    assert_error(
        await client.delete(f"{URL}/{passkey['id']}", headers=headers),
        404,
        "not_found",
    )


async def test_others_passkeys_are_invisible_test_16(
    client: AsyncClient,
    session: AsyncSession,
    make_user: Callable[..., Any],
    auth_header: Callable[..., Any],
) -> None:
    ana = await make_user(email="ana@example.ro")
    bob = await make_user(email="bob@example.ro")
    ana_passkey = await add_passkey(client, auth_header(ana))

    assert (await client.get(URL, headers=auth_header(bob))).json() == []
    assert_error(
        await client.delete(f"{URL}/{ana_passkey['id']}", headers=auth_header(bob)),
        404,
        "not_found",
    )
    assert await count(session, ana.id) == 1


@pytest.mark.parametrize("bad", ["abc", "0", "-1"])
async def test_a_bad_id_is_not_a_500(
    client: AsyncClient,
    make_user: Callable[..., Any],
    auth_header: Callable[..., Any],
    bad: str,
) -> None:
    ana = await make_user(email="ana@example.ro")
    response = await client.delete(f"{URL}/{bad}", headers=auth_header(ana))
    assert response.status_code in (404, 422)
