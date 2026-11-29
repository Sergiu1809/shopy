"""`GET`/`PUT /me/preferences` bodies (GH-20 N14, A18; PATTERN-006).

The user is never a field: the route takes it from the token (PATTERN-007). Values
are stripped; brands are kept as sent (no dedupe) and never checked against the
catalog. `search_products` reads them live (B2).
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.catalog import CategorySlug, Text, fixed_message

MAX_BRANDS = 20
Size = Annotated[Text, Field(max_length=50)]
Brand = Annotated[Text, Field(max_length=100)]
# One error under `sizes`: pydantic's own would name the bad key, which is input.
Sizes = Annotated[
    dict[CategorySlug, Size],
    fixed_message(
        "sizes",
        "Sizes must map a category slug (clothing, laundry-and-cleaning,"
        " cosmetics-and-personal-care, small-electronics, home) to a size of"
        " 1 to 50 characters.",
    ),
]


class PreferencesBody(BaseModel):
    """Replaces everything: both fields are required (A18)."""

    model_config = ConfigDict(extra="forbid")

    sizes: Sizes
    preferred_brands: Annotated[list[Brand], Field(max_length=MAX_BRANDS)]


class PreferencesOut(BaseModel):
    sizes: dict[str, str]
    preferred_brands: list[str]
