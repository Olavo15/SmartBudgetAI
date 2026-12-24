"""mfa used codes replay protection

Revision ID: 8f6224e9959a
Revises: d0b761b9505c
Create Date: 2026-12-22 17:46:48.217486

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '8f6224e9959a'
down_revision: str | None = 'd0b761b9505c'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mfa_used_codes",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("time_step", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "time_step", name="uq_mfa_used_codes_user_time_step"),
    )
    op.create_index(op.f("ix_mfa_used_codes_user_id"), "mfa_used_codes", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_mfa_used_codes_user_id"), table_name="mfa_used_codes")
    op.drop_table("mfa_used_codes")
