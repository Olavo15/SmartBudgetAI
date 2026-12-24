"""D6: registro de execução dos jobs do agendador

Revision ID: a0f63455025c
Revises: 9e1a5c6f2b47
Create Date: 2026-12-24 10:00:00.000000

Sem este registro, um job do agendador (agora num worker separado da API —
ver app/workers/scheduler.py) que silenciosamente deixa de rodar só seria
percebido pela AUSÊNCIA de um efeito esperado (ex.: nenhuma obrigação
recorrente gerada no mês), nunca por um sinal direto.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'a0f63455025c'
down_revision: str | None = '9e1a5c6f2b47'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'scheduler_runs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('job_id', sa.String(length=64), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('error_message', sa.String(length=2000), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_scheduler_runs_job_id_started_at', 'scheduler_runs', ['job_id', 'started_at'], unique=False
    )


def downgrade() -> None:
    op.drop_index('ix_scheduler_runs_job_id_started_at', table_name='scheduler_runs')
    op.drop_table('scheduler_runs')
