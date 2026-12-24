"""mfa challenge attempts counter

Revision ID: 8467b410225b
Revises: d66194c3609e
Create Date: 2026-12-23 11:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '8467b410225b'
down_revision: str | None = 'd66194c3609e'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mfa_challenges",
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("mfa_challenges", "attempts")
