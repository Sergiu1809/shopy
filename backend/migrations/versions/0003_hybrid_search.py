"""hybrid search: romanian_unaccent config, generated tsv, HNSW index (GH-14)

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29 13:41:36.207989

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TSV_EXPRESSION = "to_tsvector('romanian_unaccent'::regconfig, text)"


def upgrade() -> None:
    """Upgrade schema."""
    # Written by hand: autogenerate emits only the index (it does not compare text
    # search configurations or computed columns). `unaccent` exists since 0001.
    # Words with diacritics go through unaccent before the stemmer, so "detergenți"
    # and "detergenti" share a lexeme; the ASCII token types keep the copied stemmer.
    op.execute("CREATE TEXT SEARCH CONFIGURATION romanian_unaccent (COPY = romanian)")
    op.execute(
        "ALTER TEXT SEARCH CONFIGURATION romanian_unaccent"
        " ALTER MAPPING FOR hword, hword_part, word WITH unaccent, romanian_stem"
    )
    # A generated column cannot replace a plain one in place: drop and add, and
    # Postgres fills the existing rows (B3). No weights (N3).
    op.drop_column("kb_chunks", "tsv")
    op.add_column(
        "kb_chunks",
        sa.Column(
            "tsv",
            postgresql.TSVECTOR(),
            sa.Computed(TSV_EXPRESSION, persisted=True),
            nullable=False,
        ),
    )
    # pgvector's default m = 16, ef_construction = 64 (N6).
    op.create_index(
        op.f("ix_kb_chunks_embedding"),
        "kb_chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reverse order: the generated column depends on the configuration.
    op.drop_index(
        op.f("ix_kb_chunks_embedding"),
        table_name="kb_chunks",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.drop_column("kb_chunks", "tsv")
    op.add_column("kb_chunks", sa.Column("tsv", postgresql.TSVECTOR(), nullable=True))
    op.execute("DROP TEXT SEARCH CONFIGURATION romanian_unaccent")
