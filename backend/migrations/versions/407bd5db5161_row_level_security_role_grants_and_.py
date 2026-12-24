"""row level security role grants and policies

Revision ID: 407bd5db5161
Revises: ab038825fb44
Create Date: 2026-12-21 18:56:32.190918

"""
from collections.abc import Sequence

from alembic import op

from app.core.config import get_settings
from app.core.rls import (
    DIRECT_USER_TABLES,
    INDIRECT_POLICIES,
    RLS_APP_ROLE,
    all_setup_statements,
)

revision: str = '407bd5db5161'
down_revision: str | None = 'ab038825fb44'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    settings = get_settings()
    for statement in all_setup_statements(settings.rls_app_password):
        op.execute(statement)


def downgrade() -> None:
    for table in list(INDIRECT_POLICIES.keys()) + DIRECT_USER_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {RLS_APP_ROLE}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {RLS_APP_ROLE}")
    op.execute(f"REVOKE ALL ON SCHEMA public FROM {RLS_APP_ROLE}")
    op.execute(f"DROP OWNED BY {RLS_APP_ROLE}")
    op.execute(f"DROP ROLE IF EXISTS {RLS_APP_ROLE}")
