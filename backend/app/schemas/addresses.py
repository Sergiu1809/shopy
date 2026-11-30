"""`/me/addresses` bodies (GH-33 A2, A3; PATTERN-006).

The user is never a field (PATTERN-007), nor `is_default`: the first address is the
default and `POST /me/addresses/{id}/default` moves it. Values are stripped; the
postal code is six digits (Romanian, as the seed).
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictStr, StringConstraints

from app.schemas.catalog import Text

Label = Annotated[Text, Field(max_length=50)]
FullName = Annotated[Text, Field(max_length=100)]
Phone = Annotated[Text, Field(max_length=30)]
Street = Annotated[Text, Field(max_length=200)]
Place = Annotated[Text, Field(max_length=100)]
PostalCode = Annotated[StrictStr, StringConstraints(pattern=r"^[0-9]{6}$")]


class AddressBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Label | None = None
    full_name: FullName
    phone: Phone
    street: Street
    city: Place
    county: Place
    postal_code: PostalCode


class AddressPatch(BaseModel):
    """Only the fields sent change; only `label` may be null."""

    model_config = ConfigDict(extra="forbid")

    label: Label | None = None
    full_name: FullName = None  # type: ignore[assignment]
    phone: Phone = None  # type: ignore[assignment]
    street: Street = None  # type: ignore[assignment]
    city: Place = None  # type: ignore[assignment]
    county: Place = None  # type: ignore[assignment]
    postal_code: PostalCode = None  # type: ignore[assignment]


class AddressOut(BaseModel):
    id: int
    label: str | None
    full_name: str
    phone: str
    street: str
    city: str
    county: str
    postal_code: str
    is_default: bool
