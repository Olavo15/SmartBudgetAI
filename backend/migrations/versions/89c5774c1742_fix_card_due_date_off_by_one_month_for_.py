"""fix card due date off by one month for unpaid invoices

Revision ID: 89c5774c1742
Revises: b49cb9c1e612
Create Date: 2026-12-23 09:51:42.226249

"""
from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = '89c5774c1742'
down_revision: str | None = 'b49cb9c1e612'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    """Corrige dados já gravados com a regra antiga de vencimento (sempre
    +1 mês em relação ao fechamento, mesmo quando due_day > closing_day —
    ver app/modules/cards/domain.py). Só mexe em faturas ainda não pagas e
    parcelas ainda pendentes; faturas/parcelas já liquidadas ficam como
    estavam, para não reescrever histórico fechado."""
    connection = op.get_bind()
    connection.execute(
        text(
            """
            UPDATE invoices i
            SET due_date = CASE
                WHEN cc.due_day > cc.closing_day THEN
                    make_date(
                        date_part('year', i.closing_date)::int,
                        date_part('month', i.closing_date)::int,
                        cc.due_day
                    )
                ELSE
                    make_date(
                        date_part('year', i.closing_date + interval '1 month')::int,
                        date_part('month', i.closing_date + interval '1 month')::int,
                        cc.due_day
                    )
            END
            FROM credit_cards cc
            WHERE i.card_id = cc.id AND i.status != 'PAID'
            """
        )
    )
    connection.execute(
        text(
            """
            UPDATE card_installments ci
            SET due_date = i.due_date
            FROM invoices i
            WHERE ci.invoice_id = i.id AND ci.status = 'PENDING'
            """
        )
    )


def downgrade() -> None:
    # Correção de dados; a versão antiga do vencimento era simplesmente
    # errada (ver domain.py), não há "voltar" desejável aqui.
    pass
