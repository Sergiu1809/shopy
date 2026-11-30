"""order_confirmations; webauthn_challenges.nonce, the proposal FK and the confirm
check (GH-36)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-01 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "order_confirmations",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("proposal_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "voice_transcripts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("webauthn_credential_id", sa.BigInteger(), nullable=True),
        sa.Column("webauthn_challenge", sa.LargeBinary(), nullable=True),
        sa.Column("authenticator_data", sa.LargeBinary(), nullable=True),
        sa.Column("client_data_json", sa.LargeBinary(), nullable=True),
        sa.Column("signature", sa.LargeBinary(), nullable=True),
        sa.Column("user_verified", sa.Boolean(), nullable=True),
        sa.Column("ip", sa.Text(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "path IN ('voice', 'screen_fallback')",
            name=op.f("ck_order_confirmations_path"),
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["order_proposals.id"],
            name=op.f("fk_order_confirmations_proposal_id_order_proposals"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_order_confirmations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["webauthn_credential_id"],
            ["webauthn_credentials.id"],
            name=op.f(
                "fk_order_confirmations_webauthn_credential_id_webauthn_credentials"
            ),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_confirmations")),
        sa.UniqueConstraint(
            "proposal_id", name=op.f("uq_order_confirmations_proposal_id")
        ),
    )
    op.create_index(
        op.f("ix_order_confirmations_user_id"),
        "order_confirmations",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_order_confirmations_webauthn_credential_id"),
        "order_confirmations",
        ["webauthn_credential_id"],
        unique=False,
    )
    op.add_column(
        "webauthn_challenges", sa.Column("nonce", sa.LargeBinary(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_webauthn_challenges_proposal_id_order_proposals"),
        "webauthn_challenges",
        "order_proposals",
        ["proposal_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        op.f("ix_webauthn_challenges_proposal_id"),
        "webauthn_challenges",
        ["proposal_id"],
        unique=False,
    )
    op.create_check_constraint(
        op.f("ck_webauthn_challenges_confirm"),
        "webauthn_challenges",
        "purpose <> 'confirm_proposal'"
        " OR (proposal_id IS NOT NULL AND nonce IS NOT NULL)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("ck_webauthn_challenges_confirm"), "webauthn_challenges", type_="check"
    )
    op.drop_index(
        op.f("ix_webauthn_challenges_proposal_id"), table_name="webauthn_challenges"
    )
    op.drop_constraint(
        op.f("fk_webauthn_challenges_proposal_id_order_proposals"),
        "webauthn_challenges",
        type_="foreignkey",
    )
    op.drop_column("webauthn_challenges", "nonce")
    op.drop_index(
        op.f("ix_order_confirmations_webauthn_credential_id"),
        table_name="order_confirmations",
    )
    op.drop_index(
        op.f("ix_order_confirmations_user_id"), table_name="order_confirmations"
    )
    op.drop_table("order_confirmations")
