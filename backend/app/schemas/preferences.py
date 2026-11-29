"""`GET`/`PUT /me/preferences` bodies (GH-20 N14, A18; PATTERN-006).

The user is never a field: the route takes it from the token (PATTERN-007). Values
are stripped; brands are kept as sent (no dedupe) and never checked against the
catalog. `search_products` reads them live (B2).
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.catalog import CategorySlug, Text

MAX_BRANDS = 20
Size = Annotated[Text, Field(max_length=50)]
Brand = Annotated[Text, Field(max_length=100)]


class PreferencesBody(BaseModel):
    """Replaces everything: both fields are required (A18)."""

    model_config = ConfigDict(extra="forbid")

    sizes: dict[CategorySlug, Size]
    preferred_brands: Annotated[list[Brand], Field(max_length=MAX_BRANDS)]


class PreferencesOut(BaseModel):
    sizes: dict[str, str]
    preferred_brands: list[str]
