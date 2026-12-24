"""fix rls null guc reset and exclude user_sessions

Revision ID: 64ee0f1e9ba6
Revises: 407bd5db5161
Create Date: 2026-12-21 19:30:00.000000

Duas correções encontradas ao testar a migração anterior contra chamadas HTTP
reais:

1. `current_setting('app.current_user_id', true)::uuid` quebra com "invalid
   input syntax for type uuid: ''" assim que a conexão (reaproveitada pelo
   pool) já tiver usado essa GUC antes nesta sessão — o reset ao fim da
   transação volta pra string vazia, não NULL. Corrigido com
   `NULLIF(..., '')` em app/core/rls.py, reaplicado aqui em todas as
   políticas.
2. `user_sessions` não pode ter RLS: a autenticação busca a sessão pelo hash
   do token antes de saber de quem ela é (não dá pra exigir
   app.current_user_id numa consulta que existe pra descobrir isso). A
   segurança dessa tabela vem do hash criptográfico do token, não de RLS.

BL-01: assim como em 407bd5db5161, o SQL abaixo está congelado no estado de
2026-12-21 (sem importar `app.core.rls`), porque `journal_lines` só ganha
`user_id` direto 18 migrações depois, em 9e1a5c6f2b47.
"""
from collections.abc import Sequence

from alembic import op

revision: str = '64ee0f1e9ba6'
down_revision: str | None = '407bd5db5161'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

_CURRENT_USER_EXPR = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"

# Congelado no estado de 2026-12-21: journal_lines ainda SEM user_id
# direto. Não alterar para acompanhar app.core.rls — ver nota acima.
_DIRECT_USER_TABLES: list[str] = [
    "accounts",
    "journal_entries",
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
    "journal_lines": f"""EXISTS (
        SELECT 1 FROM journal_entries je
        WHERE je.id = journal_lines.journal_entry_id AND je.user_id = {_CURRENT_USER_EXPR}
    )""",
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
    op.execute("DROP POLICY IF EXISTS user_sessions_isolation ON user_sessions")
    op.execute("ALTER TABLE user_sessions DISABLE ROW LEVEL SECURITY")
    # Recria as demais políticas com a expressão corrigida (NULLIF).
    for statement in _enable_rls_statements():
        op.execute(statement)


def downgrade() -> None:
    op.execute(
        "CREATE POLICY user_sessions_isolation ON user_sessions "
        "USING (user_id = current_setting('app.current_user_id', true)::uuid) "
        "WITH CHECK (user_id = current_setting('app.current_user_id', true)::uuid)"
    )
    op.execute("ALTER TABLE user_sessions ENABLE ROW LEVEL SECURITY")
