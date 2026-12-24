from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.cards.service import CardService
from app.modules.identity.service import IdentityService
from app.modules.obligations.domain import RecurrenceFrequency
from app.modules.obligations.service import ObligationService
from app.modules.planning.service import PlanningService
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    transactions = TransactionService(db_session)
    category = await transactions.create_category(user.id, "Mercado", CategoryKind.EXPENSE)
    return user, ledger, wallet, transactions, category


@pytest.mark.asyncio
async def test_card_purchase_with_category_counts_toward_budget(db_session: AsyncSession):
    """BL-06 (cenário exato do relatório): compra de R$800 no cartão com
    orçamento de R$1000 em Mercado precisa mostrar Gasto: R$800,00 — antes,
    o orçamento lia só a tabela `transactions`, que uma compra de cartão
    nunca cria, e mostrava Gasto: R$0,00 com o orçamento cheio."""
    user, ledger, wallet, transactions, category = await _setup(db_session, "budgetcat-a@example.com")
    card_liability = await ledger.create_account(user.id, "Cartão", AccountType.LIABILITY)
    expense = await ledger.create_account(user.id, "Compras", AccountType.EXPENSE)
    cards = CardService(db_session)
    planning = PlanningService(db_session)
    month = date(2026, 11, 1)

    await planning.set_budget(user.id, category.id, month, Decimal("1000.00"))
    card = await cards.create_card(
        user.id, "Nubank", Decimal("2000.00"), closing_day=10, due_day=18, liability_account_id=card_liability.id
    )
    await cards.register_purchase(
        user.id, card.id, "Compra no mercado", date(2026, 11, 5), Decimal("800.00"), expense.id,
        category_id=category.id,
    )

    summary = await planning.get_month_summary(user.id, month)
    assert summary.categories[0].spent == Decimal("800.00")
    assert summary.spent_total == Decimal("800.00")


@pytest.mark.asyncio
async def test_obligation_with_category_counts_toward_budget(db_session: AsyncSession):
    user, ledger, wallet, transactions, category = await _setup(db_session, "budgetcat-b@example.com")
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)
    expense = await ledger.create_account(user.id, "Supermercado", AccountType.EXPENSE)
    obligations = ObligationService(db_session)
    planning = PlanningService(db_session)
    month = date(2026, 11, 1)

    await planning.set_budget(user.id, category.id, month, Decimal("500.00"))
    await obligations.create_obligation(
        user.id, "Feira do mês", Decimal("300.00"), date(2026, 11, 15), expense.id, liability.id,
        category_id=category.id,
    )

    summary = await planning.get_month_summary(user.id, month)
    assert summary.categories[0].spent == Decimal("300.00")


@pytest.mark.asyncio
async def test_recurring_rule_occurrences_inherit_category(db_session: AsyncSession):
    user, ledger, wallet, transactions, category = await _setup(db_session, "budgetcat-c@example.com")
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)
    expense = await ledger.create_account(user.id, "Assinaturas", AccountType.EXPENSE)
    obligations = ObligationService(db_session)
    planning = PlanningService(db_session)

    rule = await obligations.create_rule(
        user.id, "Streaming", Decimal("40.00"), RecurrenceFrequency.MONTHLY, date(2026, 1, 10),
        expense.id, liability.id, category_id=category.id,
    )
    await obligations.generate_occurrences(user.id, rule.id, up_to=date(2026, 2, 10))

    await planning.set_budget(user.id, category.id, date(2026, 2, 1), Decimal("50.00"))
    summary = await planning.get_month_summary(user.id, date(2026, 2, 1))
    assert summary.categories[0].spent == Decimal("40.00")


@pytest.mark.asyncio
async def test_reversing_categorized_card_purchase_nets_category_total_to_zero(db_session: AsyncSession):
    """A categoria é copiada para o lançamento de estorno (ver
    LedgerService.reverse_entry_for_module) — sem isto, o estorno (sem
    categoria) engrossaria "Sem categoria" em vez de anular o gasto
    categorizado original."""
    user, ledger, wallet, transactions, category = await _setup(db_session, "budgetcat-d@example.com")
    card_liability = await ledger.create_account(user.id, "Cartão", AccountType.LIABILITY)
    expense = await ledger.create_account(user.id, "Compras", AccountType.EXPENSE)
    cards = CardService(db_session)

    card = await cards.create_card(
        user.id, "Nubank", Decimal("2000.00"), closing_day=10, due_day=18, liability_account_id=card_liability.id
    )
    purchase = await cards.register_purchase(
        user.id, card.id, "Compra cancelada", date(2026, 11, 5), Decimal("300.00"), expense.id,
        category_id=category.id,
    )
    await cards.reverse_purchase(user.id, purchase.id)

    by_category = await transactions.monthly_amounts_by_category(
        user.id, TransactionKind.EXPENSE, date(2026, 11, 1), date(2026, 12, 1)
    )
    assert by_category.get(category.id, Decimal("0")) == Decimal("0")
    assert by_category.get(None, Decimal("0")) == Decimal("0")


@pytest.mark.asyncio
async def test_month_summary_reports_uncategorized_spend_separately(db_session: AsyncSession):
    """BL-06: "Sem categoria" precisa aparecer separado, para o total do
    orçamento sempre fechar com "Despesas do mês" (que soma tudo, com ou
    sem categoria)."""
    user, ledger, wallet, transactions, category = await _setup(db_session, "budgetcat-e@example.com")
    expense = await ledger.create_account(user.id, "Despesas gerais", AccountType.EXPENSE)
    planning = PlanningService(db_session)
    month = date(2026, 11, 1)

    await planning.set_budget(user.id, category.id, month, Decimal("200.00"))
    await transactions.record_expense(
        user.id, "Gasto categorizado", date(2026, 11, 5), Decimal("100.00"), wallet.id, expense.id, category.id
    )
    await transactions.record_expense(
        user.id, "Gasto sem categoria", date(2026, 11, 6), Decimal("40.00"), wallet.id, expense.id
    )

    summary = await planning.get_month_summary(user.id, month)
    assert summary.categories[0].spent == Decimal("100.00")
    assert summary.uncategorized_spent == Decimal("40.00")

    total_expense = await transactions.monthly_amount(
        user.id, TransactionKind.EXPENSE, month, date(2026, 12, 1)
    )
    assert summary.categories[0].spent + summary.uncategorized_spent == total_expense
