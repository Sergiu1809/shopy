"""Carts and order proposals (GH-35; brief §7, §12.1, §12.2; Q-017, D-018).

One cart per conversation (A1); a cart line per variant, its quantity positive (the
1–10 limit is the tools', A2). A proposal snapshots DB values: per item the unit
price, the variant version and the stock; the address as JSON; the card by id (SET
NULL when the card is deleted: the hash still holds its id). A variant a proposal
references is never deleted (RESTRICT): the admin archives it (Q-017).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# Every state of the brief §12.1 machine; GH-36 moves them (app.orders.confirmation).
PROPOSAL_STATES = (
    "PROPOSED",
    "AWAITING_BIOMETRIC",
    "SCREEN_FALLBACK",
    "CANCELLED",
    "INVALIDATED",
    "EXPIRED",
    "PLACING",
    "PLACED",
    "PAYMENT_FAILED",
)
_STATES_SQL = ", ".join(f"'{state}'" for state in PROPOSAL_STATES)


class Cart(Base):
    __tablename__ = "carts"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # Unique: one cart per conversation; it also serves the foreign key.
    conversation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("conversations.id", ondelete="CASCADE"), unique=True
    )


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        # Leads with cart_id, so it also serves the cart_id foreign key.
        UniqueConstraint("cart_id", "variant_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    cart_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("carts.id", ondelete="CASCADE")
    )
    variant_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("product_variants.id", ondelete="CASCADE"), index=True
    )
    quantity: Mapped[int] = mapped_column(Integer)


class OrderProposal(Base):
    __tablename__ = "order_proposals"
    __table_args__ = (
        CheckConstraint("kind IN ('order', 'cancellation')", name="kind"),
        CheckConstraint(f"status IN ({_STATES_SQL})", name="status"),
        CheckConstraint("subtotal_minor >= 0", name="subtotal_minor_non_negative"),
        CheckConstraint("shipping_minor >= 0", name="shipping_minor_non_negative"),
        CheckConstraint("total_minor >= 0", name="total_minor_non_negative"),
        CheckConstraint("ambiguous_count >= 0", name="ambiguous_count_non_negative"),
        CheckConstraint("proposal_hash ~ '^[0-9a-f]{64}$'", name="proposal_hash"),
        # GH-38 (A1): a cancellation names its order; an order proposal never does.
        CheckConstraint(
            "(kind = 'cancellation') = (order_id IS NOT NULL)", name="order_id_kind"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    conversation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    # No defaults: the caller always says which kind and state.
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    address_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    payment_method_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("payment_methods.id", ondelete="SET NULL"), index=True
    )
    # Money in bani (PATTERN-001).
    subtotal_minor: Mapped[int] = mapped_column(Integer)
    shipping_minor: Mapped[int] = mapped_column(Integer)
    total_minor: Mapped[int] = mapped_column(Integer)
    summary_text: Mapped[str] = mapped_column(Text)
    proposal_hash: Mapped[str] = mapped_column(Text)  # hex SHA-256 (C-005)
    ambiguous_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # GH-38 (A1): the order a cancellation cancels. `use_alter`: orders reference
    # proposals too, so this foreign key is created after both tables.
    order_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("orders.id", ondelete="RESTRICT", use_alter=True),
        index=True,
    )


class ProposalItem(Base):
    __tablename__ = "proposal_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price_minor >= 0", name="unit_price_minor_non_negative"),
        CheckConstraint(
            "stock_at_proposal >= 0", name="stock_at_proposal_non_negative"
        ),
        # Leads with proposal_id, so it also serves the proposal_id foreign key.
        UniqueConstraint("proposal_id", "variant_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    proposal_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("order_proposals.id", ondelete="CASCADE")
    )
    variant_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("product_variants.id", ondelete="RESTRICT"), index=True
    )
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price_minor: Mapped[int] = mapped_column(Integer)
    variant_version: Mapped[int] = mapped_column(Integer)
    stock_at_proposal: Mapped[int] = mapped_column(Integer)


class OrderConfirmation(Base):
    """The confirmation audit record (GH-36 A6; brief §7, §12.3, §12.5): one per
    proposal, made at its first evaluated utterance or screen tap. Every evaluated
    utterance is appended to `voice_transcripts` as `{text, classification, at}`;
    the assertion columns stay NULL until the Face ID step verifies."""

    __tablename__ = "order_confirmations"
    __table_args__ = (
        CheckConstraint("path IN ('voice', 'screen_fallback')", name="path"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    # Unique: one row per proposal; it also serves the foreign key.
    proposal_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("order_proposals.id", ondelete="CASCADE"), unique=True
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    voice_transcripts: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    path: Mapped[str] = mapped_column(Text)
    webauthn_credential_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("webauthn_credentials.id", ondelete="SET NULL"),
        index=True,
    )
    webauthn_challenge: Mapped[bytes | None] = mapped_column(LargeBinary)
    authenticator_data: Mapped[bytes | None] = mapped_column(LargeBinary)
    client_data_json: Mapped[bytes | None] = mapped_column(LargeBinary)
    signature: Mapped[bytes | None] = mapped_column(LargeBinary)
    user_verified: Mapped[bool | None] = mapped_column(Boolean)
    ip: Mapped[str | None] = mapped_column(Text)
    user_agent: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# GH-37: an order's own states (brief §7); a placed or failed order keeps its row.
# GH-38 (A5): SHIPPED is set only by the admin (P6) or a test; a PLACED order is
# cancelled through CANCELLING (refund pending) to CANCELLED.
ORDER_STATES = (
    "PLACING",
    "PLACED",
    "PAYMENT_FAILED",
    "SHIPPED",
    "CANCELLING",
    "CANCELLED",
)
_ORDER_STATES_SQL = ", ".join(f"'{state}'" for state in ORDER_STATES)


class Order(Base):
    """An order, made when a proposal reaches PLACING (GH-37; brief §7, §12.7).

    Its lines, amounts, address and card are snapshots: later edits to the catalog,
    the address book or the saved cards never change it. One order per proposal
    (unique), the backstop of brief test 14."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(f"status IN ({_ORDER_STATES_SQL})", name="status"),
        CheckConstraint("subtotal_minor >= 0", name="subtotal_minor_non_negative"),
        CheckConstraint("shipping_minor >= 0", name="shipping_minor_non_negative"),
        CheckConstraint("total_minor >= 0", name="total_minor_non_negative"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    proposal_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("order_proposals.id", ondelete="RESTRICT"), unique=True
    )
    status: Mapped[str] = mapped_column(Text)
    # Money in bani (PATTERN-001).
    subtotal_minor: Mapped[int] = mapped_column(Integer)
    shipping_minor: Mapped[int] = mapped_column(Integer)
    total_minor: Mapped[int] = mapped_column(Integer)
    address_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    payment_method_brand: Mapped[str] = mapped_column(Text)
    payment_method_last4: Mapped[str] = mapped_column(Text)
    stripe_payment_intent_id: Mapped[str | None] = mapped_column(Text, unique=True)
    confirmation_emailed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    placed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # GH-38 (A6): cancellation.
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stripe_refund_id: Mapped[str | None] = mapped_column(Text, unique=True)
    cancellation_emailed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price_minor >= 0", name="unit_price_minor_non_negative"),
        # Leads with order_id, so it also serves the order_id foreign key.
        UniqueConstraint("order_id", "variant_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="CASCADE")
    )
    variant_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("product_variants.id", ondelete="RESTRICT"), index=True
    )
    product_name_snapshot: Mapped[str] = mapped_column(Text)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price_minor: Mapped[int] = mapped_column(Integer)
