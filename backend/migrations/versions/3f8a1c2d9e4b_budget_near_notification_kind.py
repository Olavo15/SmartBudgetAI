"""U7: alerta de orçamento perto de estourar (budget_near)

Revision ID: 3f8a1c2d9e4b
Revises: 0134eeec14e1
Create Date: 2026-12-24 00:00:00.000000

"""
from collections.abc import Sequence

from alembic import op


revision: str = '3f8a1c2d9e4b'
down_revision: str | None = '0134eeec14e1'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # O tutorial promete aviso quando o orçamento está "perto de estourar",
    # mas só existia alerta para quando já tinha estourado (BUDGET_OVER) —
    # ver NotificationService.generate_weekly_alerts.
    op.execute("ALTER TYPE notification_kind ADD VALUE IF NOT EXISTS 'BUDGET_NEAR'")


def downgrade() -> None:
    # Postgres não suporta remover valores de enum (ALTER TYPE ... DROP VALUE).
    pass
