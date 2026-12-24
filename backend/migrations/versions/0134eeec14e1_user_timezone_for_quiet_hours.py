"""user timezone for quiet hours

Revision ID: 0134eeec14e1
Revises: a03079ca0ba9
Create Date: 2026-12-23 18:22:13.147355

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0134eeec14e1'
down_revision: str | None = 'a03079ca0ba9'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="America/Sao_Paulo"),
    )
    op.alter_column("users", "timezone", server_default=None)


def downgrade() -> None:
    op.drop_column("users", "timezone")
