"""Definições de Row-Level Security — fonte única usada tanto pela migração
Alembic (banco de desenvolvimento) quanto pelos testes (banco de teste), para
as duas cópias nunca ficarem dessincronizadas.

Modelo: a conexão de runtime da aplicação usa uma role restrita
(`RLS_APP_ROLE`), dona de nenhuma tabela, sem privilégio de DDL. RLS só
restringe quem não é dono da tabela — por isso a role de migração (dona das
tabelas) continua enxergando tudo normalmente, e a role de runtime só enxerga
as linhas liberadas pela política.

Cada requisição autenticada e cada job do agendador chamam
`set_rls_user` (app/core/rls_context.py) antes de qualquer consulta, que
define `app.current_user_id` com o mesmo escopo de `SET LOCAL` (só a
transação corrente). Sem essa variável definida, `current_setting(...,
true)` retorna NULL e a política nega tudo — negação por padrão.
"""

RLS_APP_ROLE = "smartbudget_app"

# NULLIF(..., '') é necessário: depois que `set_config('app.current_user_id',
# ..., true)` é usado uma vez numa conexão (pool), o "reset" ao fim da
# transação volta para STRING VAZIA, não NULL — um comportamento conhecido
# do Postgres para GUCs customizados. Sem o NULLIF, uma consulta que rode
# antes de set_rls_user() nessa mesma conexão reaproveitada quebra com
# "invalid input syntax for type uuid: ''" em vez de simplesmente negar
# tudo (que é o comportamento de negação-por-padrão desejado).
_CURRENT_USER_EXPR = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"

# Tabelas com user_id direto: política simples.
DIRECT_USER_TABLES: list[str] = [
    "accounts",
    "journal_entries",
    # D3: `journal_lines` é a maior tabela do sistema (uma linha por
    # LINHA de cada lançamento contábil, não uma por lançamento) — tinha
    # política indireta (EXISTS com junção em journal_entries), avaliada
    # por linha. `user_id` é copiado do lançamento dono (ver migração
    # 9e1a5c6f2b47) e mantido em sincronia por uma FK composta
    # (journal_entry_id, user_id) -> journal_entries (id, user_id), não só
    # por disciplina da aplicação.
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

# Tabelas sem user_id direto: dono verificado via junção com a tabela pai.
# Ordens de grandeza menores que journal_lines (uma linha por fatura/
# compra/parcela/alocação/aporte/mensagem, não uma por linha de
# lançamento contábil) — o ganho de copiar user_id aqui não compensaria
# mais uma coluna que pode ficar dessincronizada do dono real.
INDIRECT_POLICIES: dict[str, str] = {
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

# Tabelas deliberadamente SEM RLS por usuário:
# - users: não tem dono (é a própria identidade); login/registro precisam
#   consultar por e-mail antes de haver um "usuário atual".
# - user_sessions: autenticação busca a sessão pelo hash do token ANTES de
#   saber de quem é — não dá pra exigir app.current_user_id numa consulta
#   que existe justamente para descobrir qual é o current_user_id. A
#   segurança aqui vem do hash criptográfico (imprevisível), não de RLS.
# - mfa_challenges: mesmo caso de user_sessions — o ticket de MFA é buscado
#   pelo hash do challenge_token antes de sabermos de quem é a sessão.
# - mfa_used_codes: mesma razão de mfa_challenges — o código TOTP é
#   consumido durante a própria verificação de MFA, antes de haver sessão.
# - password_reset_tokens: mesma razão de mfa_challenges — o token de reset
#   é buscado pelo hash antes de sabermos de quem é a sessão (não há sessão
#   ainda nesse fluxo).
# - mfa_recovery_codes (A9): mesma razão de mfa_challenges — durante o
#   login, o código de recuperação é consumido na verificação do desafio de
#   MFA, antes de haver sessão. A segurança vem do hash do código
#   (imprevisível), não de RLS; fora do login, só é acessada já filtrada por
#   user_id explicitamente (enrollment/disable/exclusão de conta).
# - economic_indicator_points, knowledge_documents, knowledge_chunks: dados
#   compartilhados entre todos os usuários, não pertencem a ninguém.
# - alembic_version: controle interno de migração.


def role_setup_statements(password: str) -> list[str]:
    """Cria a role restrita de forma idempotente (sem privilégio de DDL)."""
    escaped_password = password.replace("'", "''")
    return [
        f"""DO $$
        BEGIN
            CREATE ROLE {RLS_APP_ROLE} LOGIN PASSWORD '{escaped_password}';
        EXCEPTION WHEN duplicate_object THEN
            ALTER ROLE {RLS_APP_ROLE} LOGIN PASSWORD '{escaped_password}';
        END
        $$;""",
    ]


def grant_statements() -> list[str]:
    """Concede o mínimo necessário (sem DDL) nas tabelas atuais e futuras.

    CONNECT não precisa ser concedido explicitamente: o Postgres libera
    CONNECT para PUBLIC em todo banco por padrão, e uma role com LOGIN já
    herda isso — tentar conceder CONNECT exigiria o nome literal do banco,
    que muda entre o banco de desenvolvimento e o de teste."""
    return [
        f"GRANT USAGE ON SCHEMA public TO {RLS_APP_ROLE}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {RLS_APP_ROLE}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {RLS_APP_ROLE}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {RLS_APP_ROLE}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {RLS_APP_ROLE}",
    ]


def enable_rls_statements() -> list[str]:
    statements: list[str] = []
    for table in DIRECT_USER_TABLES:
        statements.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        statements.append(f'DROP POLICY IF EXISTS {table}_isolation ON {table}')
        statements.append(
            f"CREATE POLICY {table}_isolation ON {table} "
            f"USING (user_id = {_CURRENT_USER_EXPR}) "
            f"WITH CHECK (user_id = {_CURRENT_USER_EXPR})"
        )
    for table, using_clause in INDIRECT_POLICIES.items():
        statements.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        statements.append(f'DROP POLICY IF EXISTS {table}_isolation ON {table}')
        statements.append(
            f"CREATE POLICY {table}_isolation ON {table} USING ({using_clause}) WITH CHECK ({using_clause})"
        )
    return statements


def all_setup_statements(password: str) -> list[str]:
    return role_setup_statements(password) + grant_statements() + enable_rls_statements()
