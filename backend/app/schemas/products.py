"""Product read models for signed-in users and the assistant's cards (GH-26 B6, B7;
C-001, Q-019).

The card is what `ui.show_products` carries; `GET /products/{id}` adds the category,
the description and the attributes. Images carry no URL and no storage key (Q-019).
Live values (`price_minor`, `stock`) are read from the database at every request
(D-010).
"""

from decimal import Decimal
from typing import Any

from pydantic import BaseModel


class VariantCardOut(BaseModel):
    id: int
    attributes: dict[str, Any]
    price_minor: int
    stock: int


class ProductCardOut(BaseModel):
    id: int
    name: str
    brand: str
    rating_avg: Decimal | None  # sent as a string, e.g. "4.30"
    rating_count: int
    variants: list[VariantCardOut]  # ordered by id


class CategoryOut(BaseModel):
    slug: str
    name: str


class ProductPublicOut(ProductCardOut):
    category: CategoryOut
    description: str
    attributes: dict[str, Any]


class ImageOut(BaseModel):
    id: int
    alt_text: str | None
    position: int


class ImagesOut(BaseModel):
    product_id: int
    images: list[ImageOut]  # ordered by position, then id
