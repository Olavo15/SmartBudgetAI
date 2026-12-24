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
"""
from collections.abc import Sequence

from alembic import op

from app.core.rls import enable_rls_statements

revision: str = '64ee0f1e9ba6'
down_revision: str | None = '407bd5db5161'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP POLICY IF EXISTS user_sessions_isolation ON user_sessions")
    op.execute("ALTER TABLE user_sessions DISABLE ROW LEVEL SECURITY")
    # Recria as demais políticas com a expressão corrigida (NULLIF).
    for statement in enable_rls_statements():
        op.execute(statement)


def downgrade() -> None:
    op.execute(
        "CREATE POLICY user_sessions_isolation ON user_sessions "
        "USING (user_id = current_setting('app.current_user_id', true)::uuid) "
        "WITH CHECK (user_id = current_setting('app.current_user_id', true)::uuid)"
    )
    op.execute("ALTER TABLE user_sessions ENABLE ROW LEVEL SECURITY")
