"""row level security role grants and policies

Revision ID: 407bd5db5161
Revises: ab038825fb44
Create Date: 2026-12-21 18:56:32.190918

BL-01: esta migração NÃO importa as listas de `app.core.rls` — elas
refletem o estado ATUAL do código e já incluem `journal_lines` como tabela
de `user_id` direto (ver migração 9e1a5c6f2b47, 18 migrações à frente).
Numa base nova, esta migração roda muito antes de `journal_lines.user_id`
existir, e o Postgres recusaria a política por coluna inexistente. O SQL
abaixo é o retrato congelado do que existia quando esta migração foi
escrita: `journal_lines` ainda com a política indireta (EXISTS via
journal_entries).
"""
from collections.abc import Sequence

from alembic import op

from app.core.config import get_settings
from app.core.rls import RLS_APP_ROLE, grant_statements, role_setup_statements

revision: str = '407bd5db5161'
down_revision: str | None = 'ab038825fb44'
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
    settings = get_settings()
    statements = (
        role_setup_statements(settings.rls_app_password)
        + grant_statements()
        + _enable_rls_statements()
    )
    for statement in statements:
        op.execute(statement)


def downgrade() -> None:
    for table in list(_INDIRECT_POLICIES.keys()) + _DIRECT_USER_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {RLS_APP_ROLE}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {RLS_APP_ROLE}")
    op.execute(f"REVOKE ALL ON SCHEMA public FROM {RLS_APP_ROLE}")
    op.execute(f"DROP OWNED BY {RLS_APP_ROLE}")
    op.execute(f"DROP ROLE IF EXISTS {RLS_APP_ROLE}")
