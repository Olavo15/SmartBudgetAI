"""BL-04: vínculos de estorno para pagamentos, dívidas e faturas de cartão

Revision ID: b1c4f0a7d2e8
Revises: a0f63455025c
Create Date: 2026-12-24 15:00:00.000000

Um pagamento, uma compra de cartão ou uma dívida cadastrados com o valor
errado não tinham conserto depois de confirmados. A compra de cartão já
tinha estorno (CardService.reverse_purchase); faltavam:

1. `payments.reversed_at` — marca um pagamento como estornado
   (PaymentService.reverse_payment).
2. `card_installments.paid_by_payment_id` — qual pagamento quitou a
   parcela. Sem o vínculo, estornar um pagamento de uma fatura que foi
   REABERTA por uma compra nova (ver CardService._get_or_create_invoice)
   não teria como distinguir as parcelas quitadas por ESTE pagamento das
   quitadas por um pagamento anterior já válido.
3. `debts.journal_entry_id` — o lançamento da contratação, para poder
   estorná-lo ao cancelar a dívida (DebtService.cancel). Nulo para dívidas
   criadas antes desta coluna existir; essas não podem ser canceladas.
4. `debt_installment_status` ganha o valor `canceled`, liberado ao
   cancelar uma dívida sem parcelas pagas.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b1c4f0a7d2e8'
down_revision: str | None = 'a0f63455025c'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column(
        "card_installments", sa.Column("paid_by_payment_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        "fk_card_installments_paid_by_payment_id", "card_installments", "payments",
        ["paid_by_payment_id"], ["id"],
    )
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_card_installments_paid_by_payment_id "
            "ON card_installments (paid_by_payment_id)"
        )

    op.add_column("debts", sa.Column("journal_entry_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_debts_journal_entry_id", "debts", "journal_entries", ["journal_entry_id"], ["id"],
    )
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_debts_journal_entry_id "
            "ON debts (journal_entry_id)"
        )

    op.execute("ALTER TYPE debt_installment_status ADD VALUE IF NOT EXISTS 'canceled'")


def downgrade() -> None:
    # Postgres não suporta remover um valor de ENUM — downgrade completo
    # exigiria recriar o tipo; como nenhuma linha usa 'canceled' só por
    # existir o valor, deixamos o tipo como está (mesmo padrão de outras
    # migrações deste projeto que adicionam valor de enum).
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_debts_journal_entry_id")
    op.drop_constraint("fk_debts_journal_entry_id", "debts", type_="foreignkey")
    op.drop_column("debts", "journal_entry_id")

    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_card_installments_paid_by_payment_id")
    op.drop_constraint("fk_card_installments_paid_by_payment_id", "card_installments", type_="foreignkey")
    op.drop_column("card_installments", "paid_by_payment_id")

    op.drop_column("payments", "reversed_at")
