"""Passkey registration: `POST /webauthn/register/options` and `/verify` (GH-34;
brief §12.5, §14; D-012; C-001; the WebAuthn External entry).

A software authenticator (`tests/webauthn_soft.py`) plays the iPhone. Every
challenge is single use and expires after 5 minutes (A3); it is consumed even when
the verification fails. Library errors are 400 `webauthn_invalid` and never echo
the input.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import assert_error
from tests.webauthn_soft import SoftAuthenticator, b64url

OPTIONS = "/webauthn/register/options"
VERIFY = "/webauthn/register/verify"
ORIGIN = "https://app.test"
RP_ID = "app.test"


@pytest.fixture
async def ana(make_user: Callable[..., Any], auth_header: Callable[..., Any]) -> Any:
    user = await make_user(email="ana@example.ro")
    return user, auth_header(user)


async def options_for(client: AsyncClient, headers: dict[str, str]) -> Any:
    response = await client.post(OPTIONS, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def credentials(session: AsyncSession, user_id: int) -> list[Any]:
    result = await session.execute(
        text(
            "SELECT credential_id, public_key, sign_count, transports, last_used_at"
            " FROM webauthn_credentials WHERE user_id = :u ORDER BY id"
        ),
        {"u": user_id},
    )
    return list(result.all())


async def register(
    client: AsyncClient,
    headers: dict[str, str],
    authenticator: SoftAuthenticator | None = None,
    **forge: Any,
) -> Any:
    options = await options_for(client, headers)
    body = (authenticator or SoftAuthenticator()).register(
        options, origin=forge.pop("origin", ORIGIN), **forge
    )
    return await client.post(VERIFY, json=body, headers=headers)


async def test_options_shape(client: AsyncClient, ana: Any) -> None:
    user, headers = ana
    options = await options_for(client, headers)

    assert options["rp"] == {"id": RP_ID, "name": "Shopy"}
    assert options["user"]["name"] == "ana@example.ro"
    assert options["attestation"] == "none"
    assert options["timeout"] == 300_000
    selection = options["authenticatorSelection"]
    assert selection["userVerification"] == "required"
    assert selection["residentKey"] == "preferred"
    assert selection["authenticatorAttachment"] == "platform"
    algs = [p["alg"] for p in options["pubKeyCredParams"]]
    assert sorted(algs) == [-257, -7]
    assert options["excludeCredentials"] == []
    assert len(options["challenge"]) >= 43  # 32 random bytes in base64url


async def test_options_store_a_register_challenge(
    client: AsyncClient, session: AsyncSession, ana: Any
) -> None:
    user, headers = ana
    options = await options_for(client, headers)

    rows = (
        await session.execute(
            text(
                "SELECT purpose, challenge, proposal_id, used_at,"
                " expires_at - now() AS ttl FROM webauthn_challenges"
                " WHERE user_id = :u"
            ),
            {"u": user.id},
        )
    ).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.purpose == "register"
    assert b64url(bytes(row.challenge)) == options["challenge"]
    assert len(bytes(row.challenge)) == 32
    assert row.proposal_id is None and row.used_at is None
    assert 280 <= row.ttl.total_seconds() <= 300


async def test_verify_stores_the_credential(
    client: AsyncClient, session: AsyncSession, ana: Any
) -> None:
    user, headers = ana
    authenticator = SoftAuthenticator()
    response = await register(client, headers, authenticator)

    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"id", "transports", "created_at", "last_used_at"}
    assert body["transports"] == ["internal", "hybrid"]
    assert body["last_used_at"] is None
    rows = await credentials(session, user.id)
    assert len(rows) == 1
    assert bytes(rows[0].credential_id) == authenticator.credential_id
    assert bytes(rows[0].public_key) == authenticator.cose_public_key()
    assert rows[0].sign_count == 0
    used = await session.execute(
        text("SELECT used_at FROM webauthn_challenges WHERE user_id = :u"),
        {"u": user.id},
    )
    assert used.scalar_one() is not None


async def test_options_exclude_existing_credentials(
    client: AsyncClient, ana: Any
) -> None:
    _, headers = ana
    authenticator = SoftAuthenticator()
    assert (await register(client, headers, authenticator)).status_code == 201

    options = await options_for(client, headers)
    assert options["excludeCredentials"] == [
        {
            "id": b64url(authenticator.credential_id),
            "type": "public-key",
            "transports": ["internal", "hybrid"],
        }
    ]


async def test_a_reused_challenge_is_rejected(
    client: AsyncClient, session: AsyncSession, ana: Any
) -> None:
    user, headers = ana
    options = await options_for(client, headers)
    first = SoftAuthenticator().register(options, origin=ORIGIN)
    assert (await client.post(VERIFY, json=first, headers=headers)).status_code == 201

    second = SoftAuthenticator().register(options, origin=ORIGIN)
    assert_error(
        await client.post(VERIFY, json=second, headers=headers),
        400,
        "webauthn_invalid",
    )
    assert len(await credentials(session, user.id)) == 1


async def test_an_expired_challenge_is_rejected(
    client: AsyncClient, session: AsyncSession, ana: Any
) -> None:
    user, headers = ana
    options = await options_for(client, headers)
    await session.execute(
        text(
            "UPDATE webauthn_challenges SET expires_at = now() - interval '1 second'"
            " WHERE user_id = :u"
        ),
        {"u": user.id},
    )
    body = SoftAuthenticator().register(options, origin=ORIGIN)

    assert_error(
        await client.post(VERIFY, json=body, headers=headers), 400, "webauthn_invalid"
    )
    assert await credentials(session, user.id) == []


async def test_another_users_challenge_is_rejected(
    client: AsyncClient,
    session: AsyncSession,
    ana: Any,
    make_user: Callable[..., Any],
    auth_header: Callable[..., Any],
) -> None:
    _, ana_headers = ana
    bob = await make_user(email="bob@example.ro")
    options = await options_for(client, ana_headers)
    body = SoftAuthenticator().register(options, origin=ORIGIN)

    assert_error(
        await client.post(VERIFY, json=body, headers=auth_header(bob)),
        400,
        "webauthn_invalid",
    )
    assert await credentials(session, bob.id) == []


async def test_an_unknown_challenge_is_rejected(
    client: AsyncClient, session: AsyncSession, ana: Any
) -> None:
    user, headers = ana
    options = await options_for(client, headers)
    body = SoftAuthenticator().register(
        options, origin=ORIGIN, challenge=b64url(b"\x01" * 32)
    )

    assert_error(
        await client.post(VERIFY, json=body, headers=headers), 400, "webauthn_invalid"
    )
    assert await credentials(session, user.id) == []


@pytest.mark.parametrize(
    "forge",
    [
        {"origin": "https://evil.test"},
        {"origin": "http://app.test"},
        {"rp_id": "evil.test"},
        {"user_verified": False},
        {"user_present": False},
        {"client_type": "webauthn.get"},
    ],
    ids=["origin", "scheme", "rp_id", "uv_off", "up_off", "type"],
)
async def test_a_forged_registration_is_rejected_and_consumes_the_challenge(
    client: AsyncClient, session: AsyncSession, ana: Any, forge: dict[str, Any]
) -> None:
    user, headers = ana
    options = await options_for(client, headers)
    forged = SoftAuthenticator().register(options, **{"origin": ORIGIN, **forge})

    error = assert_error(
        await client.post(VERIFY, json=forged, headers=headers),
        400,
        "webauthn_invalid",
    )
    assert "evil" not in error["message"]
    assert await credentials(session, user.id) == []
    # Consumed even on a failed verification: the honest retry is refused too.
    honest = SoftAuthenticator().register(options, origin=ORIGIN)
    assert_error(
        await client.post(VERIFY, json=honest, headers=headers),
        400,
        "webauthn_invalid",
    )


async def test_a_duplicate_credential_is_409(
    client: AsyncClient,
    session: AsyncSession,
    ana: Any,
    make_user: Callable[..., Any],
    auth_header: Callable[..., Any],
) -> None:
    user, headers = ana
    authenticator = SoftAuthenticator()
    assert (await register(client, headers, authenticator)).status_code == 201

    assert_error(
        await register(client, headers, authenticator), 409, "credential_exists"
    )
    bob = await make_user(email="bob@example.ro")
    assert_error(
        await register(client, auth_header(bob), authenticator),
        409,
        "credential_exists",
    )
    assert len(await credentials(session, user.id)) == 1
    assert await credentials(session, bob.id) == []


@pytest.mark.parametrize("path", [OPTIONS, VERIFY])
async def test_requires_a_token(client: AsyncClient, path: str) -> None:
    assert_error(await client.post(path, json={}), 401, "unauthorized")


@pytest.mark.parametrize(
    "mutate",
    [
        lambda b: b.pop("response"),
        lambda b: b.update(type="password"),
        lambda b: b["response"].update(clientDataJSON="not base64url!"),
        lambda b: b["response"].update(transports=["teleport"]),
        lambda b: b.update(extra="x"),
    ],
    ids=["no_response", "type", "base64", "transport", "extra_field"],
)
async def test_a_malformed_body_is_422(
    client: AsyncClient, ana: Any, mutate: Callable[[dict[str, Any]], Any]
) -> None:
    _, headers = ana
    options = await options_for(client, headers)
    body = SoftAuthenticator().register(options, origin=ORIGIN)
    mutate(body)

    assert_error(
        await client.post(VERIFY, json=body, headers=headers),
        422,
        "validation_error",
        fields=True,
    )


async def test_garbage_attestation_is_400(client: AsyncClient, ana: Any) -> None:
    _, headers = ana
    options = await options_for(client, headers)
    body = SoftAuthenticator().register(options, origin=ORIGIN)
    body["response"]["attestationObject"] = b64url(b"\xff\x00garbage")

    assert_error(
        await client.post(VERIFY, json=body, headers=headers), 400, "webauthn_invalid"
    )


async def test_options_are_rate_limited_per_ip(client: AsyncClient, ana: Any) -> None:
    _, headers = ana
    for _ in range(30):
        assert (await client.post(OPTIONS, headers=headers)).status_code == 200

    error = assert_error(
        await client.post(OPTIONS, headers=headers), 429, "rate_limited"
    )
    assert error
