"""case insensitive unique email

Revision ID: 0cc50c396a93
Revises: 1bcc6599d534
Create Date: 2026-12-23 16:40:48.007554

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0cc50c396a93'
down_revision: str | None = '1bcc6599d534'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # A19: normaliza o que já existe antes de trocar a constraint — sem
    # isso, qualquer linha com e-mail em maiúsculas sobreviveria fora do
    # padrão que o resto do sistema passa a assumir (IdentityService.
    # register grava sempre em minúsculas a partir de agora).
    op.execute("UPDATE users SET email = lower(email)")
    op.drop_index("ix_users_email", table_name="users")
    op.create_index("ix_users_email_lower", "users", [sa.text("lower(email)")], unique=True)


def downgrade() -> None:
    op.drop_index("ix_users_email_lower", table_name="users")
    op.create_index("ix_users_email", "users", ["email"], unique=True)
