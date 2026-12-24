"""D2: índices faltando em FKs de alto volume

Revision ID: 7c2e5f9a1b3d
Revises: 3f8a1c2d9e4b
Create Date: 2026-12-24 00:10:00.000000

"""
from collections.abc import Sequence

from alembic import op


revision: str = '7c2e5f9a1b3d'
down_revision: str | None = '3f8a1c2d9e4b'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

# D2: sem estes índices, cada exclusão/consulta por essas FKs (ex.: checar
# se um lançamento pertence a um pagamento/obrigação/compra de cartão antes
# de excluir — ver AccountRepository.is_owned_by_another_module) varria a
# tabela inteira, de TODOS os usuários, a cada chamada. `CONCURRENTLY` evita
# travar a tabela inteira durante a criação (relevante em produção, com a
# tabela já populada); por isso cada `CREATE INDEX` roda fora da transação
# da migração, num bloco autocommit — `CREATE INDEX CONCURRENTLY` não pode
# rodar dentro de uma transação.
_INDEXES = [
    ("ix_payments_journal_entry_id", "payments", "journal_entry_id"),
    ("ix_obligations_journal_entry_id", "obligations", "journal_entry_id"),
    ("ix_card_purchases_journal_entry_id", "card_purchases", "journal_entry_id"),
    ("ix_transactions_category_id", "transactions", "category_id"),
    ("ix_credit_cards_liability_account_id", "credit_cards", "liability_account_id"),
]


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for index_name, table_name, column_name in _INDEXES:
            op.execute(f'CREATE INDEX CONCURRENTLY IF NOT EXISTS {index_name} ON {table_name} ({column_name})')
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_journal_entries_user_id_occurred_on "
            "ON journal_entries (user_id, occurred_on)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_journal_entries_user_id_occurred_on")
        for index_name, _table_name, _column_name in reversed(_INDEXES):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {index_name}")
