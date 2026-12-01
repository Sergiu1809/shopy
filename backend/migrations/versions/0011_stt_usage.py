"""usage_ledger operation 'stt' (GH-51)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-01 13:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # By hand: autogenerate does not compare CHECKs (PATTERN-020).
    op.drop_constraint(op.f("ck_usage_ledger_operation"), "usage_ledger", type_="check")
    op.create_check_constraint(
        op.f("ck_usage_ledger_operation"),
        "usage_ledger",
        "operation IN ('embedding', 'llm_input', 'llm_output', 'stt')",
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Fails while stt rows exist: cost history is never deleted silently.
    op.drop_constraint(op.f("ck_usage_ledger_operation"), "usage_ledger", type_="check")
    op.create_check_constraint(
        op.f("ck_usage_ledger_operation"),
        "usage_ledger",
        "operation IN ('embedding', 'llm_input', 'llm_output')",
    )
