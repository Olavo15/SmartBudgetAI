"""mfa pending secret ttl and session binding

Revision ID: d66194c3609e
Revises: 89c5774c1742
Create Date: 2026-12-23 10:03:03.189846

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'd66194c3609e'
down_revision: str | None = '89c5774c1742'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("mfa_secret_pending_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("mfa_secret_pending_session_hash", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "mfa_secret_pending_session_hash")
    op.drop_column("users", "mfa_secret_pending_at")
