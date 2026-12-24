from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, ValidationAppError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.debts.domain import DebtStatus, InstallmentStatus
from app.modules.debts.service import DebtService
from app.modules.identity.service import IdentityService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    cash = await ledger.create_account(user.id, "Conta corrente", AccountType.ASSET)
    liability = await ledger.create_account(user.id, "Empréstimo", AccountType.LIABILITY)
    interest_expense = await ledger.create_account(user.id, "Juros pagos", AccountType.EXPENSE)
    return user, ledger, cash, liability, interest_expense


@pytest.mark.asyncio
async def test_create_debt_books_principal_and_splits_installments(db_session: AsyncSession):
    user, ledger, cash, liability, _ = await _setup(db_session, "debt-a@example.com")
    debts = DebtService(db_session)

    debt = await debts.create_debt(
        user.id, "Empréstimo pessoal", Decimal("1000.00"), 3, date(2026, 12, 1), cash.id, liability.id
    )

    assert await ledger.get_balance(user.id, cash.id) == Decimal("1000.00")
    assert await ledger.get_balance(user.id, liability.id) == Decimal("1000.00")

    installments = await debts.list_installments(user.id, debt.id)
    assert [i.principal_component for i in installments] == [
        Decimal("333.34"),
        Decimal("333.33"),
        Decimal("333.33"),
    ]
    assert sum(i.principal_component for i in installments) == Decimal("1000.00")
    assert [i.due_date for i in installments] == [date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1)]


@pytest.mark.asyncio
async def test_create_debt_with_interest_requires_expense_account(db_session: AsyncSession):
    user, ledger, cash, liability, _ = await _setup(db_session, "debt-b@example.com")
    debts = DebtService(db_session)

    with pytest.raises(ValidationAppError):
        await debts.create_debt(
            user.id,
            "Empréstimo com juros",
            Decimal("1000.00"),
            2,
            date(2026, 12, 1),
            cash.id,
            liability.id,
            total_interest=Decimal("100.00"),
        )


@pytest.mark.asyncio
async def test_create_debt_splits_interest_across_installments(db_session: AsyncSession):
    user, ledger, cash, liability, interest_expense = await _setup(db_session, "debt-c@example.com")
    debts = DebtService(db_session)

    debt = await debts.create_debt(
        user.id,
        "Empréstimo com juros",
        Decimal("900.00"),
        3,
        date(2026, 12, 1),
        cash.id,
        liability.id,
        total_interest=Decimal("100.00"),
        interest_expense_account_id=interest_expense.id,
    )

    installments = await debts.list_installments(user.id, debt.id)
    assert sum(i.principal_component for i in installments) == Decimal("900.00")
    assert sum(i.interest_component for i in installments) == Decimal("100.00")


@pytest.mark.asyncio
async def test_debt_settles_when_all_installments_are_paid(db_session: AsyncSession):
    user, ledger, cash, liability, _ = await _setup(db_session, "debt-d@example.com")
    debts = DebtService(db_session)

    debt = await debts.create_debt(
        user.id, "Empréstimo curto", Decimal("200.00"), 2, date(2026, 12, 1), cash.id, liability.id
    )
    installments = await debts.list_installments(user.id, debt.id)

    await debts.mark_installment_paid(user.id, installments[0].id)
    debt = await debts.get_debt(user.id, debt.id)
    assert debt.status == DebtStatus.ACTIVE

    await debts.mark_installment_paid(user.id, installments[1].id)
    debt = await debts.get_debt(user.id, debt.id)
    assert debt.status == DebtStatus.SETTLED
    assert all(i.status == InstallmentStatus.PAID for i in await debts.list_installments(user.id, debt.id))


@pytest.mark.asyncio
async def test_create_debt_rejects_another_users_interest_expense_account(db_session: AsyncSession):
    """Regressão A1: cash_account_id/liability_account_id já eram
    validados via post_entry, mas interest_expense_account_id só seria
    usado (e validado) bem depois, na primeira parcela paga com juros —
    sem checar na criação, um usuário conseguia apontar a despesa de juros
    para a conta de outro."""
    user, ledger, cash, liability, _ = await _setup(db_session, "debt-e@example.com")
    intruder, intruder_ledger, _, _, _ = await _setup(db_session, "debt-e-intruso@example.com")
    debts = DebtService(db_session)

    with pytest.raises(ForbiddenError):
        await debts.create_debt(
            user.id,
            "Empréstimo com juros de outro",
            Decimal("900.00"),
            9,
            date(2026, 12, 1),
            cash.id,
            liability.id,
            total_interest=Decimal("100.00"),
            interest_expense_account_id=(
                [a for a in await intruder_ledger.list_accounts(intruder.id) if a.name == "Carteira"][0].id
            ),
        )


@pytest.mark.asyncio
async def test_pre_existing_debt_does_not_touch_cash_and_offsets_opening_balance_equity(
    db_session: AsyncSession,
):
    """Regressão A15: uma dívida marcada como "já existente" (contraída
    antes de começar a usar o app) não pode lançar o principal como caixa
    recebido HOJE — não há dinheiro novo entrando. A contrapartida precisa
    ser o patrimônio inicial, igual ao "Quanto você tem hoje?" de contas."""
    user, ledger, cash, liability, _ = await _setup(db_session, "debt-f@example.com")
    debts = DebtService(db_session)

    cash_balance_before = await ledger.get_balance(user.id, cash.id)

    await debts.create_debt(
        user.id,
        "Financiamento antigo",
        Decimal("5000.00"),
        10,
        date(2026, 12, 1),
        None,
        liability.id,
        is_pre_existing=True,
    )

    assert await ledger.get_balance(user.id, cash.id) == cash_balance_before
    assert await ledger.get_balance(user.id, liability.id) == Decimal("5000.00")

    accounts = await ledger.list_accounts(user.id)
    equity_accounts = [a for a in accounts if a.name == "Patrimônio inicial"]
    assert len(equity_accounts) == 1
    assert await ledger.get_balance(user.id, equity_accounts[0].id) == Decimal("-5000.00")


@pytest.mark.asyncio
async def test_pre_existing_debt_requires_no_cash_account_but_new_debt_does(db_session: AsyncSession):
    user, ledger, cash, liability, _ = await _setup(db_session, "debt-g@example.com")
    debts = DebtService(db_session)

    with pytest.raises(ValidationAppError):
        await debts.create_debt(
            user.id, "Sem conta de caixa", Decimal("100.00"), 1, date(2026, 12, 1), None, liability.id
        )


@pytest.mark.asyncio
async def test_new_debt_books_principal_on_the_contracted_date_not_the_first_installment_date(
    db_session: AsyncSession,
):
    """Regressão A15: uma dívida nova lança o principal em `contracted_on`
    (quando o dinheiro de verdade entrou), não em `first_due_date` (que
    normalmente é semanas/meses depois) — senão o caixa recebido só
    aparecia no histórico de patrimônio na data da primeira parcela."""
    user, ledger, cash, liability, _ = await _setup(db_session, "debt-h@example.com")
    debts = DebtService(db_session)

    await debts.create_debt(
        user.id,
        "Empréstimo novo",
        Decimal("300.00"),
        3,
        date(2027, 1, 15),
        cash.id,
        liability.id,
        contracted_on=date(2026, 12, 1),
    )

    # Saldo "como estava" antes da data de contratação ainda não inclui o
    # empréstimo — só passa a incluir a partir de contracted_on.
    assert await ledger.get_balance_as_of(user.id, cash.id, date(2026, 11, 30)) == Decimal("0.00")
    assert await ledger.get_balance_as_of(user.id, cash.id, date(2026, 12, 1)) == Decimal("300.00")
