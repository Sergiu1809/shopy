"""Every model, so Base.metadata is complete for Alembic and the tests."""

from app.models.base import Base
from app.models.catalog import (
    Category,
    Product,
    ProductImage,
    ProductVariant,
    Review,
    StorePolicy,
)
from app.models.conversation import Conversation, Message
from app.models.indexing import KbChunk, ReindexOutbox
from app.models.order import (
    Cart,
    CartItem,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderProposal,
    ProposalItem,
)
from app.models.payment import PaymentMethod
from app.models.store import Store
from app.models.usage import UsageLedger
from app.models.user import Address, RefreshToken, User, UserPreferences
from app.models.webauthn import WebAuthnChallenge, WebAuthnCredential

__all__ = [
    "Address",
    "Base",
    "Cart",
    "CartItem",
    "Category",
    "Conversation",
    "KbChunk",
    "Message",
    "Order",
    "OrderConfirmation",
    "OrderItem",
    "OrderProposal",
    "PaymentMethod",
    "Product",
    "ProductImage",
    "ProductVariant",
    "ProposalItem",
    "RefreshToken",
    "ReindexOutbox",
    "Review",
    "Store",
    "StorePolicy",
    "UsageLedger",
    "User",
    "UserPreferences",
    "WebAuthnChallenge",
    "WebAuthnCredential",
]
