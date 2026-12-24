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

BL-01: o SQL de política é congelado aqui (não importado de
`app.core.rls`), igual a 407bd5db5161 e 64ee0f1e9ba6. Se `app.core.rls`
ganhar uma tabela nova no futuro cuja coluna só existe em migrações
posteriores, importar a lista dinâmica faria esta migração antiga quebrar
numa base nova — exatamente o defeito corrigido aqui.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '9e1a5c6f2b47'
down_revision: str | None = '7c2e5f9a1b3d'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

_CURRENT_USER_EXPR = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"

# Congelado no estado de 2026-12-24 (journal_lines JÁ com user_id direto,
# adicionado acima nesta mesma migração). Não importar de app.core.rls —
# ver nota acima.
_DIRECT_USER_TABLES: list[str] = [
    "accounts",
    "journal_entries",
    "journal_lines",
    "credit_cards",
    "debts",
    "categorization_models",
    "forecast_snapshots",
    "categorization_feedback",
    "feedback_entries",
    "memory_facts",
    "notification_preferences",
    "notifications",
    "recurring_rules",
    "obligations",
    "payments",
    "budgets",
    "goals",
    "conversations",
    "categories",
    "transactions",
]

_INDIRECT_POLICIES: dict[str, str] = {
    "invoices": f"""EXISTS (
        SELECT 1 FROM credit_cards cc
        WHERE cc.id = invoices.card_id AND cc.user_id = {_CURRENT_USER_EXPR}
    )""",
    "card_purchases": f"""EXISTS (
        SELECT 1 FROM credit_cards cc
        WHERE cc.id = card_purchases.card_id AND cc.user_id = {_CURRENT_USER_EXPR}
    )""",
    "card_installments": f"""EXISTS (
        SELECT 1 FROM card_purchases cp
        JOIN credit_cards cc ON cc.id = cp.card_id
        WHERE cp.id = card_installments.purchase_id AND cc.user_id = {_CURRENT_USER_EXPR}
    )""",
    "debt_installments": f"""EXISTS (
        SELECT 1 FROM debts d
        WHERE d.id = debt_installments.debt_id AND d.user_id = {_CURRENT_USER_EXPR}
    )""",
    "payment_allocations": f"""EXISTS (
        SELECT 1 FROM payments p
        WHERE p.id = payment_allocations.payment_id AND p.user_id = {_CURRENT_USER_EXPR}
    )""",
    "goal_contributions": f"""EXISTS (
        SELECT 1 FROM goals g
        WHERE g.id = goal_contributions.goal_id AND g.user_id = {_CURRENT_USER_EXPR}
    )""",
    "messages": f"""EXISTS (
        SELECT 1 FROM conversations c
        WHERE c.id = messages.conversation_id AND c.user_id = {_CURRENT_USER_EXPR}
    )""",
}


def _enable_rls_statements() -> list[str]:
    statements: list[str] = []
    for table in _DIRECT_USER_TABLES:
        statements.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        statements.append(f'DROP POLICY IF EXISTS {table}_isolation ON {table}')
        statements.append(
            f"CREATE POLICY {table}_isolation ON {table} "
            f"USING (user_id = {_CURRENT_USER_EXPR}) "
            f"WITH CHECK (user_id = {_CURRENT_USER_EXPR})"
        )
    for table, using_clause in _INDIRECT_POLICIES.items():
        statements.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        statements.append(f'DROP POLICY IF EXISTS {table}_isolation ON {table}')
        statements.append(
            f"CREATE POLICY {table}_isolation ON {table} USING ({using_clause}) WITH CHECK ({using_clause})"
        )
    return statements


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

    for statement in _enable_rls_statements():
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
