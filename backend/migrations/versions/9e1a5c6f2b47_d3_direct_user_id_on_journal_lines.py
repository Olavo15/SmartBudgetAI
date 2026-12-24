"""D3: user_id direto em journal_lines, política de RLS sem EXISTS

Revision ID: 9e1a5c6f2b47
Revises: 7c2e5f9a1b3d
Create Date: 2026-12-24 09:00:00.000000

A política de `journal_lines` (a maior tabela do sistema) era indireta —
um `EXISTS` com junção em `journal_entries`, avaliado por LINHA. Copia
`user_id` para `journal_lines` (preenchido a partir do lançamento dono,
com FK composta `(journal_entry_id, user_id)` para impedir que as duas
colunas um dia divirjam) e troca a política por uma comparação direta,
igual às outras tabelas de `DIRECT_USER_TABLES`.

As demais tabelas de `INDIRECT_POLICIES` (invoices, card_purchases,
card_installments, debt_installments, payment_allocations,
goal_contributions, messages) continuam com `EXISTS` de propósito — são
ordens de grandeza menores que `journal_lines` (uma por fatura/compra/
parcela/alocação/aporte/mensagem, não uma por LINHA de cada lançamento
contábil), e duplicar `user_id` nelas sem o mesmo ganho de desempenho só
aumentaria a superfície de colunas que podem ficar dessincronizadas.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.rls import enable_rls_statements

revision: str = '9e1a5c6f2b47'
down_revision: str | None = '7c2e5f9a1b3d'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("journal_lines", sa.Column("user_id", sa.Uuid(), nullable=True))
    op.execute(
        "UPDATE journal_lines jl SET user_id = je.user_id "
        "FROM journal_entries je WHERE je.id = jl.journal_entry_id"
    )
    op.alter_column("journal_lines", "user_id", nullable=False)
    op.create_foreign_key(
        "fk_journal_lines_user_id_users", "journal_lines", "users", ["user_id"], ["id"]
    )

    # FK composta exige que o lado referenciado (journal_entries) tenha uma
    # constraint UNIQUE exatamente nas colunas (id, user_id) — além da PK em
    # id sozinho.
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS uq_journal_entries_id_user_id "
            "ON journal_entries (id, user_id)"
        )
    op.execute(
        "ALTER TABLE journal_entries ADD CONSTRAINT uq_journal_entries_id_user_id "
        "UNIQUE USING INDEX uq_journal_entries_id_user_id"
    )
    # A FK simples de journal_entry_id (da migração de criação da tabela)
    # precisa sair: duas FKs cobrindo a mesma coluna deixam
    # JournalEntry.lines/JournalLine.entry ambíguos sobre qual usar como
    # condição de JOIN (ver app/modules/accounts/models.py).
    op.drop_constraint("journal_lines_journal_entry_id_fkey", "journal_lines", type_="foreignkey")
    op.create_foreign_key(
        "fk_journal_lines_entry_user", "journal_lines", "journal_entries",
        ["journal_entry_id", "user_id"], ["id", "user_id"],
    )

    with op.get_context().autocommit_block():
        op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_journal_lines_user_id ON journal_lines (user_id)")

    for statement in enable_rls_statements():
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS journal_lines_isolation ON journal_lines")
    op.execute(
        f"""CREATE POLICY journal_lines_isolation ON journal_lines USING (
            EXISTS (
                SELECT 1 FROM journal_entries je
                WHERE je.id = journal_lines.journal_entry_id
                AND je.user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
            )
        ) WITH CHECK (
            EXISTS (
                SELECT 1 FROM journal_entries je
                WHERE je.id = journal_lines.journal_entry_id
                AND je.user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
            )
        )"""
    )
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_journal_lines_user_id")
    op.drop_constraint("fk_journal_lines_entry_user", "journal_lines", type_="foreignkey")
    op.create_foreign_key(
        "journal_lines_journal_entry_id_fkey", "journal_lines", "journal_entries", ["journal_entry_id"], ["id"]
    )
    op.drop_constraint("uq_journal_entries_id_user_id", "journal_entries", type_="unique")
    op.drop_constraint("fk_journal_lines_user_id_users", "journal_lines", type_="foreignkey")
    op.drop_column("journal_lines", "user_id")
