"""usage_ledger operation 'tts' (GH-52)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-01 13:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # By hand: autogenerate does not compare CHECKs (PATTERN-020).
    op.drop_constraint(op.f("ck_usage_ledger_operation"), "usage_ledger", type_="check")
    op.create_check_constraint(
        op.f("ck_usage_ledger_operation"),
        "usage_ledger",
        "operation IN ('embedding', 'llm_input', 'llm_output', 'stt', 'tts')",
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Fails while tts rows exist: cost history is never deleted silently.
    op.drop_constraint(op.f("ck_usage_ledger_operation"), "usage_ledger", type_="check")
    op.create_check_constraint(
        op.f("ck_usage_ledger_operation"),
        "usage_ledger",
        "operation IN ('embedding', 'llm_input', 'llm_output', 'stt')",
    )
