"""B13 — exclusão definitiva e exportação de conta (direitos de eliminação e
portabilidade da LGPD, ver docs/LGPD.md seção 4). Testa que delete_account
realmente limpa TODA tabela com dado do usuário (não só as "óbvias"), na
ordem certa de dependência, e que export_account_data devolve uma cópia
estruturada sem nenhum segredo/hash de autenticação."""

import time
from datetime import date
from decimal import Decimal

import pyotp
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidCredentialError, InvalidMfaCodeError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.cards.service import CardService
from app.modules.debts.service import DebtService
from app.modules.identity.service import IdentityService
from app.modules.memory.models import MemoryFact
from app.modules.notifications.models import NotificationPreference
from app.modules.obligations.domain import RecurrenceFrequency
from app.modules.obligations.service import ObligationService
from app.modules.payments.domain import PaymentTargetType
from app.modules.payments.service import AllocationInput, PaymentService
from app.modules.planning.service import PlanningService
from app.modules.smartai.domain import MessageRole
from app.modules.smartai.models import Conversation, Message
from app.modules.transactions.domain import CategoryKind
from app.modules.transactions.service import TransactionService

_PASSWORD = "s3nha-forte"


async def _build_rich_account(db_session: AsyncSession, email: str):
    """Cria um usuário com dado espalhado por praticamente todo módulo do
    sistema — cartão com compra parcelada (fatura + parcelas), dívida com
    parcelas, obrigação recorrente, pagamento com alocação, meta com aporte,
    conversa com mensagem, preferência de notificação e fato de memória."""
    identity = IdentityService(db_session)
    user = await identity.register(email, _PASSWORD, "Teste")

    ledger = LedgerService(db_session)
    wallet = [a for a in await ledger.list_accounts(user.id) if a.name == "Carteira"][0]
    expense = [a for a in await ledger.list_accounts(user.id) if a.name == "Despesas"][0]

    liability = await ledger.create_account(user.id, "Fatura do cartão", AccountType.LIABILITY)
    cards = CardService(db_session)
    card = await cards.create_card(user.id, "Cartão", Decimal("2000.00"), 10, 18, liability.id)
    await cards.register_purchase(
        user.id, card.id, "Compra parcelada", date(2026, 11, 5), Decimal("300.00"), expense.id, installments_count=3
    )

    debt_liability = await ledger.create_account(user.id, "Empréstimo", AccountType.LIABILITY)
    debts = DebtService(db_session)
    debt = await debts.create_debt(
        user.id, "Empréstimo pessoal", Decimal("1000.00"), 5, date(2026, 12, 1), wallet.id, debt_liability.id
    )

    obligation_liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)
    obligations = ObligationService(db_session)
    rule = await obligations.create_rule(
        user.id, "Internet", Decimal("100.00"), RecurrenceFrequency.MONTHLY,
        date(2026, 1, 10), expense.id, obligation_liability.id,
    )
    await obligations.generate_occurrences(user.id, rule.id, up_to=date(2026, 2, 10))

    installments = await debts.list_installments(user.id, debt.id)
    first_installment = installments[0]
    payments = PaymentService(db_session)
    await payments.register_payment(
        user.id, "Pagamento parcial", date(2026, 12, 1), wallet.id,
        [
            AllocationInput(
                PaymentTargetType.DEBT_INSTALLMENT,
                first_installment.id,
                first_installment.principal_component + first_installment.interest_component,
            )
        ],
    )

    planning = PlanningService(db_session)
    goal = await planning.create_goal(user.id, "Viagem", Decimal("5000.00"))
    await planning.add_contribution(user.id, goal.id, Decimal("200.00"), date(2026, 12, 1))

    transactions = TransactionService(db_session)
    category = await transactions.create_category(user.id, "Mercado", CategoryKind.EXPENSE)
    await transactions.record_expense(user.id, "Mercado", date(2026, 12, 1), Decimal("50.00"), wallet.id, expense.id, category_id=category.id)

    conversation = Conversation(user_id=user.id, title="Conversa de teste")
    db_session.add(conversation)
    await db_session.flush()
    db_session.add(Message(conversation_id=conversation.id, role=MessageRole.USER, content="Oi"))

    db_session.add(NotificationPreference(user_id=user.id))
    db_session.add(MemoryFact(user_id=user.id, kind="preference", key="time", value="noite"))
    await db_session.flush()

    return user


async def _table_count(db_session: AsyncSession, table: str, column: str, user_id) -> int:
    result = await db_session.execute(text(f"SELECT COUNT(*) FROM {table} WHERE {column} = :v"), {"v": str(user_id)})
    return result.scalar_one()


@pytest.mark.asyncio
async def test_delete_account_requires_correct_password(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("del-senha@example.com", _PASSWORD, "Teste")

    with pytest.raises(InvalidCredentialError):
        await identity.delete_account(user, "senha-errada", None)

    assert await _table_count(db_session, "users", "id", user.id) == 1


@pytest.mark.asyncio
async def test_delete_account_requires_mfa_code_when_enabled(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("del-mfa@example.com", _PASSWORD, "Teste")
    enrollment = await identity.start_mfa_enrollment(user, _PASSWORD, "sessao")
    await identity.confirm_mfa_enrollment(user, pyotp.TOTP(enrollment.secret).now())

    with pytest.raises(InvalidMfaCodeError):
        await identity.delete_account(user, _PASSWORD, None)
    with pytest.raises(InvalidMfaCodeError):
        await identity.delete_account(user, _PASSWORD, "000000")

    assert await _table_count(db_session, "users", "id", user.id) == 1

    code = pyotp.TOTP(enrollment.secret).at(time.time() + 30)
    await identity.delete_account(user, _PASSWORD, code)
    assert await _table_count(db_session, "users", "id", user.id) == 0


@pytest.mark.asyncio
async def test_delete_account_removes_every_table_with_user_data(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await _build_rich_account(db_session, "del-completo@example.com")
    user_id = user.id

    # Confere que os dados foram criados de verdade antes de apagar — senão
    # o teste "passaria" mesmo que delete_account não fizesse nada.
    before = await identity.export_account_data(user)
    assert len(before["card_purchases"]) == 1
    assert len(before["card_installments"]) == 3
    assert len(before["debt_installments"]) == 5

    await identity.delete_account(user, _PASSWORD, None)

    direct_tables = [
        "accounts", "journal_entries", "credit_cards", "debts", "forecast_snapshots",
        "notification_preferences", "notifications", "recurring_rules", "obligations", "payments",
        "goals", "conversations", "categories", "transactions", "memory_facts",
    ]
    for table in direct_tables:
        assert await _table_count(db_session, table, "user_id", user_id) == 0, f"{table} ainda tem linhas"

    # Tabelas indiretas: já não há nenhuma conta/cartão/dívida/pagamento do
    # usuário, então uma contagem total da tabela (sem WHERE) é só delas
    # mesmas, já que o teste roda isolado numa transação própria.
    for table in [
        "journal_lines", "invoices", "card_purchases", "card_installments",
        "debt_installments", "payment_allocations", "goal_contributions", "messages",
    ]:
        result = await db_session.execute(text(f"SELECT COUNT(*) FROM {table}"))
        assert result.scalar_one() == 0, f"{table} ainda tem linhas"

    assert await _table_count(db_session, "users", "id", user_id) == 0


@pytest.mark.asyncio
async def test_export_account_data_includes_financial_data_and_excludes_auth_secrets(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await _build_rich_account(db_session, "export-completo@example.com")

    export = await identity.export_account_data(user)

    assert export["user"]["email"] == "export-completo@example.com"
    assert len(export["accounts"]) >= 1
    assert len(export["transactions"]) == 1
    assert len(export["card_purchases"]) == 1
    assert len(export["card_installments"]) == 3
    assert len(export["debts"]) == 1
    assert len(export["goals"]) == 1
    assert len(export["goal_contributions"]) == 1
    assert len(export["conversations"]) == 1
    assert len(export["messages"]) == 1

    # Hashes de sessão/MFA/reset nunca entram no export — não têm valor de
    # portabilidade e são material sensível de autenticação.
    for table in ["user_sessions", "mfa_challenges", "mfa_used_codes", "password_reset_tokens"]:
        assert table not in export
