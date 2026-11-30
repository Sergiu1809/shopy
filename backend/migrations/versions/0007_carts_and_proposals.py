"""carts, cart_items, order_proposals, proposal_items; product_variants.archived_at
(GH-35)

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-30 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATES = (
    "'PROPOSED', 'AWAITING_BIOMETRIC', 'SCREEN_FALLBACK', 'CANCELLED', 'INVALIDATED',"
    " 'EXPIRED', 'PLACING', 'PLACED', 'PAYMENT_FAILED'"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "product_variants",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "carts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_carts_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_carts_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_carts")),
        sa.UniqueConstraint("conversation_id", name=op.f("uq_carts_conversation_id")),
    )
    op.create_index(op.f("ix_carts_user_id"), "carts", ["user_id"], unique=False)
    op.create_table(
        "cart_items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("cart_id", sa.BigInteger(), nullable=False),
        sa.Column("variant_id", sa.BigInteger(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "quantity > 0", name=op.f("ck_cart_items_quantity_positive")
        ),
        sa.ForeignKeyConstraint(
            ["cart_id"],
            ["carts.id"],
            name=op.f("fk_cart_items_cart_id_carts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["variant_id"],
            ["product_variants.id"],
            name=op.f("fk_cart_items_variant_id_product_variants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cart_items")),
        sa.UniqueConstraint(
            "cart_id", "variant_id", name=op.f("uq_cart_items_cart_id_variant_id")
        ),
    )
    op.create_index(
        op.f("ix_cart_items_variant_id"), "cart_items", ["variant_id"], unique=False
    )
    op.create_table(
        "order_proposals",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "address_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("payment_method_id", sa.BigInteger(), nullable=True),
        sa.Column("subtotal_minor", sa.Integer(), nullable=False),
        sa.Column("shipping_minor", sa.Integer(), nullable=False),
        sa.Column("total_minor", sa.Integer(), nullable=False),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column("proposal_hash", sa.Text(), nullable=False),
        sa.Column(
            "ambiguous_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('order', 'cancellation')", name=op.f("ck_order_proposals_kind")
        ),
        sa.CheckConstraint(
            f"status IN ({STATES})", name=op.f("ck_order_proposals_status")
        ),
        sa.CheckConstraint(
            "subtotal_minor >= 0",
            name=op.f("ck_order_proposals_subtotal_minor_non_negative"),
        ),
        sa.CheckConstraint(
            "shipping_minor >= 0",
            name=op.f("ck_order_proposals_shipping_minor_non_negative"),
        ),
        sa.CheckConstraint(
            "total_minor >= 0",
            name=op.f("ck_order_proposals_total_minor_non_negative"),
        ),
        sa.CheckConstraint(
            "ambiguous_count >= 0",
            name=op.f("ck_order_proposals_ambiguous_count_non_negative"),
        ),
        sa.CheckConstraint(
            "proposal_hash ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_order_proposals_proposal_hash"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_order_proposals_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["payment_method_id"],
            ["payment_methods.id"],
            name=op.f("fk_order_proposals_payment_method_id_payment_methods"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_order_proposals_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_proposals")),
    )
    op.create_index(
        op.f("ix_order_proposals_conversation_id"),
        "order_proposals",
        ["conversation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_order_proposals_payment_method_id"),
        "order_proposals",
        ["payment_method_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_order_proposals_user_id"),
        "order_proposals",
        ["user_id"],
        unique=False,
    )
    op.create_table(
        "proposal_items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("proposal_id", sa.BigInteger(), nullable=False),
        sa.Column("variant_id", sa.BigInteger(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_minor", sa.Integer(), nullable=False),
        sa.Column("variant_version", sa.Integer(), nullable=False),
        sa.Column("stock_at_proposal", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "quantity > 0", name=op.f("ck_proposal_items_quantity_positive")
        ),
        sa.CheckConstraint(
            "unit_price_minor >= 0",
            name=op.f("ck_proposal_items_unit_price_minor_non_negative"),
        ),
        sa.CheckConstraint(
            "stock_at_proposal >= 0",
            name=op.f("ck_proposal_items_stock_at_proposal_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["order_proposals.id"],
            name=op.f("fk_proposal_items_proposal_id_order_proposals"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["variant_id"],
            ["product_variants.id"],
            name=op.f("fk_proposal_items_variant_id_product_variants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proposal_items")),
        sa.UniqueConstraint(
            "proposal_id",
            "variant_id",
            name=op.f("uq_proposal_items_proposal_id_variant_id"),
        ),
    )
    op.create_index(
        op.f("ix_proposal_items_variant_id"),
        "proposal_items",
        ["variant_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_proposal_items_variant_id"), table_name="proposal_items")
    op.drop_table("proposal_items")
    op.drop_index(op.f("ix_order_proposals_user_id"), table_name="order_proposals")
    op.drop_index(
        op.f("ix_order_proposals_payment_method_id"), table_name="order_proposals"
    )
    op.drop_index(
        op.f("ix_order_proposals_conversation_id"), table_name="order_proposals"
    )
    op.drop_table("order_proposals")
    op.drop_index(op.f("ix_cart_items_variant_id"), table_name="cart_items")
    op.drop_table("cart_items")
    op.drop_index(op.f("ix_carts_user_id"), table_name="carts")
    op.drop_table("carts")
    op.drop_column("product_variants", "archived_at")
