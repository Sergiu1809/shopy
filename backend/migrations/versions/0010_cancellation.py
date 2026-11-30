"""cancellation: order_proposals.order_id, orders cancellation columns (GH-38)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-01 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_ORDER_STATES = "status IN ('PLACING', 'PLACED', 'PAYMENT_FAILED')"
NEW_ORDER_STATES = (
    "status IN ('PLACING', 'PLACED', 'PAYMENT_FAILED', 'SHIPPED', 'CANCELLING',"
    " 'CANCELLED')"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "order_proposals", sa.Column("order_id", sa.BigInteger(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_order_proposals_order_id_orders"),
        "order_proposals",
        "orders",
        ["order_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        op.f("ix_order_proposals_order_id"),
        "order_proposals",
        ["order_id"],
        unique=False,
    )
    op.create_check_constraint(
        op.f("ck_order_proposals_order_id_kind"),
        "order_proposals",
        "(kind = 'cancellation') = (order_id IS NOT NULL)",
    )
    op.add_column(
        "orders", sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("orders", sa.Column("stripe_refund_id", sa.Text(), nullable=True))
    op.add_column(
        "orders",
        sa.Column("cancellation_emailed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_unique_constraint(
        op.f("uq_orders_stripe_refund_id"), "orders", ["stripe_refund_id"]
    )
    op.drop_constraint(op.f("ck_orders_status"), "orders", type_="check")
    op.create_check_constraint(op.f("ck_orders_status"), "orders", NEW_ORDER_STATES)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f("ck_orders_status"), "orders", type_="check")
    op.create_check_constraint(op.f("ck_orders_status"), "orders", OLD_ORDER_STATES)
    op.drop_constraint(op.f("uq_orders_stripe_refund_id"), "orders", type_="unique")
    op.drop_column("orders", "cancellation_emailed_at")
    op.drop_column("orders", "stripe_refund_id")
    op.drop_column("orders", "cancelled_at")
    op.drop_constraint(
        op.f("ck_order_proposals_order_id_kind"), "order_proposals", type_="check"
    )
    op.drop_index(op.f("ix_order_proposals_order_id"), table_name="order_proposals")
    op.drop_constraint(
        op.f("fk_order_proposals_order_id_orders"),
        "order_proposals",
        type_="foreignkey",
    )
    op.drop_column("order_proposals", "order_id")
