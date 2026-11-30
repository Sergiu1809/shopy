"""A software WebAuthn platform authenticator for tests (GH-34).

Makes `navigator.credentials.create()` results the way a browser would send them
(the `RegistrationResponseJSON` shape of `@simplewebauthn/browser`): an EC P-256
(ES256) key pair, `fmt: "none"` attestation, CBOR through py_webauthn's own encoder.
Every field can be bent to forge one failure at a time (origin, RP ID, UV flag,
challenge, type). No network, no real device.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import struct
from dataclasses import dataclass, field
from typing import Any

from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers import bytes_to_base64url, encode_cbor

FLAG_UP = 0x01
FLAG_UV = 0x04
FLAG_AT = 0x40


def b64url(raw: bytes) -> str:
    return bytes_to_base64url(raw)


@dataclass
class SoftAuthenticator:
    """One credential: a fresh id and P-256 key per instance."""

    credential_id: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    private_key: ec.EllipticCurvePrivateKey = field(
        default_factory=lambda: ec.generate_private_key(ec.SECP256R1())
    )
    sign_count: int = 0

    def cose_public_key(self) -> bytes:
        numbers = self.private_key.public_key().public_numbers()
        return encode_cbor(
            {
                1: 2,  # kty: EC2
                3: -7,  # alg: ES256
                -1: 1,  # crv: P-256
                -2: numbers.x.to_bytes(32, "big"),
                -3: numbers.y.to_bytes(32, "big"),
            }
        )

    def register(
        self,
        options: dict[str, Any],
        *,
        origin: str,
        rp_id: str | None = None,
        user_verified: bool = True,
        user_present: bool = True,
        challenge: str | None = None,
        client_type: str = "webauthn.create",
        transports: list[str] | None = None,
    ) -> dict[str, Any]:
        """The JSON a browser posts after `create()` with these options.

        `options` is the server's `PublicKeyCredentialCreationOptionsJSON`; the RP ID
        and challenge come from it unless overridden (to forge a failure).
        """
        client_data = json.dumps(
            {
                "type": client_type,
                "challenge": challenge or options["challenge"],
                "origin": origin,
                "crossOrigin": False,
            },
            separators=(",", ":"),
        ).encode()
        flags = FLAG_AT
        if user_present:
            flags |= FLAG_UP
        if user_verified:
            flags |= FLAG_UV
        auth_data = (
            hashlib.sha256((rp_id or options["rp"]["id"]).encode()).digest()
            + bytes([flags])
            + struct.pack(">I", self.sign_count)
            + bytes(16)  # AAGUID: zeros, as iOS sends with fmt none
            + struct.pack(">H", len(self.credential_id))
            + self.credential_id
            + self.cose_public_key()
        )
        attestation = encode_cbor({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return {
            "id": b64url(self.credential_id),
            "rawId": b64url(self.credential_id),
            "type": "public-key",
            "authenticatorAttachment": "platform",
            "clientExtensionResults": {},
            "response": {
                "clientDataJSON": b64url(client_data),
                "attestationObject": b64url(attestation),
                "transports": ["internal", "hybrid"]
                if transports is None
                else transports,
            },
        }

    def authenticate(
        self,
        options: dict[str, Any],
        *,
        origin: str,
        rp_id: str | None = None,
        user_verified: bool = True,
        user_present: bool = True,
        challenge: str | None = None,
        client_type: str = "webauthn.get",
        sign_count: int | None = None,
        bad_signature: bool = False,
    ) -> dict[str, Any]:
        """The JSON a browser posts after `navigator.credentials.get()` (GH-36).

        `options` is the server's `PublicKeyCredentialRequestOptionsJSON`. Each
        assertion bumps the sign count by one unless `sign_count` forces a value.
        """
        from cryptography.hazmat.primitives import hashes

        self.sign_count = self.sign_count + 1 if sign_count is None else sign_count
        client_data = json.dumps(
            {
                "type": client_type,
                "challenge": challenge or options["challenge"],
                "origin": origin,
                "crossOrigin": False,
            },
            separators=(",", ":"),
        ).encode()
        flags = 0
        if user_present:
            flags |= FLAG_UP
        if user_verified:
            flags |= FLAG_UV
        auth_data = (
            hashlib.sha256((rp_id or options["rpId"]).encode()).digest()
            + bytes([flags])
            + struct.pack(">I", self.sign_count)
        )
        signature = self.private_key.sign(
            auth_data + hashlib.sha256(client_data).digest(),
            ec.ECDSA(hashes.SHA256()),
        )
        if bad_signature:
            signature = self.private_key.sign(b"other", ec.ECDSA(hashes.SHA256()))
        return {
            "id": b64url(self.credential_id),
            "rawId": b64url(self.credential_id),
            "type": "public-key",
            "authenticatorAttachment": "platform",
            "clientExtensionResults": {},
            "response": {
                "clientDataJSON": b64url(client_data),
                "authenticatorData": b64url(auth_data),
                "signature": b64url(signature),
            },
        }
