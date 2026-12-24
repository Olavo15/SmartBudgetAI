"""BL06: category_id em journal_entries, card_purchases, obligations e recurring_rules

Revision ID: c3e8a1f6b9d4
Revises: b1c4f0a7d2e8
Create Date: 2026-12-24 16:00:00.000000

O orçamento por categoria (e "gasto por categoria" dos relatórios) somava
só a tabela `transactions` — compra de cartão, obrigação e regra
recorrente nunca criam uma `Transaction`, só uma `JournalEntry`, e esse
gasto real era invisível para qualquer agregação "por categoria" (ver
JournalRepository.sum_signed_amount_by_category).

`journal_entries.category_id` é a nova fonte única: backfilled a partir
de `transactions.category_id` para todo lançamento manual já existente.
`card_purchases`/`obligations`/`recurring_rules` ganham a mesma coluna,
igual a `Transaction.category_id` já tinha, para a tela de cada módulo
mostrar/editar a categoria sem precisar juntar com `journal_entries`.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c3e8a1f6b9d4'
down_revision: str | None = 'b1c4f0a7d2e8'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("journal_entries", sa.Column("category_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_journal_entries_category_id", "journal_entries", "categories", ["category_id"], ["id"]
    )
    op.execute(
        "UPDATE journal_entries je SET category_id = t.category_id "
        "FROM transactions t WHERE t.journal_entry_id = je.id AND t.category_id IS NOT NULL"
    )
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_journal_entries_category_id "
            "ON journal_entries (category_id)"
        )

    op.add_column("card_purchases", sa.Column("category_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_card_purchases_category_id", "card_purchases", "categories", ["category_id"], ["id"]
    )

    op.add_column("obligations", sa.Column("category_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_obligations_category_id", "obligations", "categories", ["category_id"], ["id"]
    )

    op.add_column("recurring_rules", sa.Column("category_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_recurring_rules_category_id", "recurring_rules", "categories", ["category_id"], ["id"]
    )

    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_card_purchases_category_id "
            "ON card_purchases (category_id)"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_obligations_category_id "
            "ON obligations (category_id)"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_recurring_rules_category_id "
            "ON recurring_rules (category_id)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_recurring_rules_category_id")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_obligations_category_id")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_card_purchases_category_id")
    op.drop_constraint("fk_recurring_rules_category_id", "recurring_rules", type_="foreignkey")
    op.drop_column("recurring_rules", "category_id")
    op.drop_constraint("fk_obligations_category_id", "obligations", type_="foreignkey")
    op.drop_column("obligations", "category_id")
    op.drop_constraint("fk_card_purchases_category_id", "card_purchases", type_="foreignkey")
    op.drop_column("card_purchases", "category_id")

    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_journal_entries_category_id")
    op.drop_constraint("fk_journal_entries_category_id", "journal_entries", type_="foreignkey")
    op.drop_column("journal_entries", "category_id")
