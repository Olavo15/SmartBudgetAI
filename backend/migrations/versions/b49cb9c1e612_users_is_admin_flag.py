"""users is admin flag

Revision ID: b49cb9c1e612
Revises: 0e4e3c5f1e3a
Create Date: 2026-12-22 17:46:49.693931

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b49cb9c1e612'
down_revision: str | None = '0e4e3c5f1e3a'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.alter_column("users", "is_admin", server_default=None)


def downgrade() -> None:
    op.drop_column("users", "is_admin")
