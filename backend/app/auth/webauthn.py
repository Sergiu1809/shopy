"""Passkey registration and authentication with py_webauthn 3.x (GH-34, GH-36;
brief §12.5; D-012; the WebAuthn External entry).

The relying party (RP ID, name, origin) comes from the env only; the api refuses to
start without it. Options: no attestation, a platform authenticator (A5), resident
key preferred, user verification required, ES256 or RS256, 5 minutes. Verification
requires user presence and verification; any library error becomes one fixed
`WebAuthnInvalid`, never the library's message (it can quote client input).
"""

import os
import secrets
from dataclasses import dataclass
from typing import Any

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import options_to_json_dict, parse_client_data_json
from webauthn.helpers.cose import COSEAlgorithmIdentifier
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AttestationConveyancePreference,
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

CHALLENGE_BYTES = 32
CHALLENGE_TTL_S = 5 * 60  # A3
ALGORITHMS = [
    COSEAlgorithmIdentifier.ECDSA_SHA_256,
    COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256,
]


def new_challenge() -> bytes:
    return secrets.token_bytes(CHALLENGE_BYTES)


class WebAuthnInvalid(Exception):
    """The response did not verify; the reason is never sent to the client."""


@dataclass(frozen=True)
class RelyingParty:
    id: str
    name: str
    origin: str


def relying_party() -> RelyingParty:
    """`WEBAUTHN_RP_ID`, `WEBAUTHN_RP_NAME`, `WEBAUTHN_ORIGIN`; each required."""
    values = {}
    for name in ("WEBAUTHN_RP_ID", "WEBAUTHN_RP_NAME", "WEBAUTHN_ORIGIN"):
        value = os.environ.get(name)
        if not value:
            raise RuntimeError(f"{name} is not set")
        values[name] = value
    return RelyingParty(
        id=values["WEBAUTHN_RP_ID"],
        name=values["WEBAUTHN_RP_NAME"],
        origin=values["WEBAUTHN_ORIGIN"],
    )


@dataclass(frozen=True)
class ExistingCredential:
    credential_id: bytes
    transports: list[str]


def _transports(values: list[str]) -> list[AuthenticatorTransport]:
    known = {t.value: t for t in AuthenticatorTransport}
    return [known[v] for v in values if v in known]


def registration_options(
    rp: RelyingParty,
    *,
    user_handle: bytes,
    user_name: str,
    challenge: bytes,
    exclude: list[ExistingCredential],
) -> dict[str, Any]:
    """`PublicKeyCredentialCreationOptionsJSON` for `navigator.credentials.create`."""
    options = generate_registration_options(
        rp_id=rp.id,
        rp_name=rp.name,
        user_id=user_handle,
        user_name=user_name,
        user_display_name=user_name,
        challenge=challenge,
        timeout=CHALLENGE_TTL_S * 1000,
        attestation=AttestationConveyancePreference.NONE,
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM,
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(
                id=c.credential_id, transports=_transports(c.transports) or None
            )
            for c in exclude
        ],
        supported_pub_key_algs=ALGORITHMS,
    )
    return dict(options_to_json_dict(options))


def client_challenge(client_data_json: bytes) -> bytes:
    """The challenge the client signed, to find our stored one (not yet trusted)."""
    try:
        return parse_client_data_json(client_data_json).challenge
    except (WebAuthnException, ValueError, TypeError, KeyError):
        raise WebAuthnInvalid from None


@dataclass(frozen=True)
class VerifiedCredential:
    credential_id: bytes
    public_key: bytes
    sign_count: int


def verify_registration(
    rp: RelyingParty, credential: dict[str, Any], expected_challenge: bytes
) -> VerifiedCredential:
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=expected_challenge,
            expected_rp_id=rp.id,
            expected_origin=rp.origin,
            require_user_presence=True,
            require_user_verification=True,
            supported_pub_key_algs=ALGORITHMS,
        )
    except (WebAuthnException, ValueError, TypeError, KeyError):
        raise WebAuthnInvalid from None
    return VerifiedCredential(
        credential_id=verified.credential_id,
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
    )


def authentication_options(
    rp: RelyingParty, *, challenge: bytes, allow: list[ExistingCredential]
) -> dict[str, Any]:
    """`PublicKeyCredentialRequestOptionsJSON` for `navigator.credentials.get`
    (GH-36): the user's own passkeys, user verification required, 5 minutes."""
    options = generate_authentication_options(
        rp_id=rp.id,
        challenge=challenge,
        timeout=CHALLENGE_TTL_S * 1000,
        allow_credentials=[
            PublicKeyCredentialDescriptor(
                id=c.credential_id, transports=_transports(c.transports) or None
            )
            for c in allow
        ],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return dict(options_to_json_dict(options))


@dataclass(frozen=True)
class VerifiedAssertion:
    new_sign_count: int
    user_verified: bool


def verify_authentication(
    rp: RelyingParty,
    credential: dict[str, Any],
    *,
    expected_challenge: bytes,
    public_key: bytes,
    sign_count: int,
) -> VerifiedAssertion:
    """Signature, challenge, origin, RP ID, user verification and sign count."""
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=expected_challenge,
            expected_rp_id=rp.id,
            expected_origin=rp.origin,
            credential_public_key=public_key,
            credential_current_sign_count=sign_count,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, TypeError, KeyError):
        raise WebAuthnInvalid from None
    return VerifiedAssertion(
        new_sign_count=verified.new_sign_count,
        user_verified=verified.user_verified,
    )
