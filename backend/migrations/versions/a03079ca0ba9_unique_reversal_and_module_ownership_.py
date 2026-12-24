"""unique reversal and module ownership guard

Revision ID: a03079ca0ba9
Revises: 0cc50c396a93
Create Date: 2026-12-23 16:58:29.265693

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'a03079ca0ba9'
down_revision: str | None = '0cc50c396a93'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "uq_journal_entries_reverses_entry_id",
        "journal_entries",
        ["reverses_entry_id"],
        unique=True,
        postgresql_where=sa.text("reverses_entry_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_journal_entries_reverses_entry_id", table_name="journal_entries")
