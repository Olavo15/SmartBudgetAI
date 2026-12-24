"""Rede de segurança contra deriva (B13): se um módulo novo adicionar uma
tabela com dado pessoal e registrá-la em app.core.rls (para RLS funcionar),
mas ESQUECER de adicionar essa mesma tabela em
IdentityService._ACCOUNT_DELETION_ORDER, delete_account/export_account_data
silenciosamente deixariam essa tabela de fora — este teste falha nesse
cenário em vez de deixar passar despercebido."""

from app.core.rls import DIRECT_USER_TABLES, INDIRECT_POLICIES
from app.modules.identity.service import _ACCOUNT_DELETION_ORDER, _INDIRECT_TABLE_OWNERSHIP

# Tabelas deliberadamente sem RLS (ver app/core/rls.py) que ainda guardam
# `user_id` direto e por isso precisam ser cobertas por _ACCOUNT_DELETION_ORDER.
_TABLES_WITHOUT_RLS_BUT_USER_SCOPED = {
    "mfa_used_codes",
    "mfa_challenges",
    "mfa_recovery_codes",
    "password_reset_tokens",
    "user_sessions",
}


def test_deletion_order_has_no_duplicates():
    assert len(_ACCOUNT_DELETION_ORDER) == len(set(_ACCOUNT_DELETION_ORDER))


def test_deletion_order_covers_every_rls_table_and_the_auth_only_tables():
    expected = set(DIRECT_USER_TABLES) | set(INDIRECT_POLICIES) | _TABLES_WITHOUT_RLS_BUT_USER_SCOPED
    actual = set(_ACCOUNT_DELETION_ORDER)
    missing = expected - actual
    assert not missing, f"Tabelas com RLS por usuário mas fora de _ACCOUNT_DELETION_ORDER: {missing}"


def test_indirect_table_ownership_covers_exactly_the_same_tables_as_rls():
    assert set(_INDIRECT_TABLE_OWNERSHIP) == set(INDIRECT_POLICIES)
