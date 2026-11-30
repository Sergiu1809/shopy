"""Passkey bodies (GH-34; PATTERN-006): the `RegistrationResponseJSON` a browser (or
`@simplewebauthn/browser`) posts after `navigator.credentials.create()`."""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, StringConstraints

Base64Url = Annotated[
    StrictStr,
    StringConstraints(pattern=r"^[A-Za-z0-9_-]+$", min_length=1, max_length=16_384),
]
Transport = Literal["ble", "cable", "hybrid", "internal", "nfc", "smart-card", "usb"]


class AttestationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clientDataJSON: Base64Url  # the browser's names
    attestationObject: Base64Url
    transports: list[Transport] = Field(default_factory=list, max_length=8)
    # Sent by the browser's JSON form; the server reads the attestation instead.
    authenticatorData: Base64Url | None = None
    publicKey: Base64Url | None = None
    publicKeyAlgorithm: int | None = None


class RegistrationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Base64Url
    rawId: Base64Url
    type: Literal["public-key"]
    response: AttestationResponse
    authenticatorAttachment: Literal["platform", "cross-platform"] | None = None
    clientExtensionResults: dict[str, Any] = Field(default_factory=dict)


class AssertionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clientDataJSON: Base64Url
    authenticatorData: Base64Url
    signature: Base64Url
    userHandle: Base64Url | None = None


class AuthenticationBody(BaseModel):
    """The `AuthenticationResponseJSON` posted after `navigator.credentials.get()`
    (GH-36)."""

    model_config = ConfigDict(extra="forbid")

    id: Base64Url
    rawId: Base64Url
    type: Literal["public-key"]
    response: AssertionResponse
    authenticatorAttachment: Literal["platform", "cross-platform"] | None = None
    clientExtensionResults: dict[str, Any] = Field(default_factory=dict)


class PasskeyOut(BaseModel):
    """No key material, no credential id."""

    id: int
    transports: list[str]
    created_at: datetime
    last_used_at: datetime | None
