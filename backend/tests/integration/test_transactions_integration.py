from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError, ValidationAppError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.identity.service import IdentityService
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    savings = await ledger.create_account(user.id, "Poupança", AccountType.ASSET)
    salary = await ledger.create_account(user.id, "Salário", AccountType.INCOME)
    groceries = await ledger.create_account(user.id, "Mercado", AccountType.EXPENSE)
    return user, ledger, wallet, savings, salary, groceries


@pytest.mark.asyncio
async def test_archived_account_rejects_new_expense(db_session: AsyncSession):
    """U13: uma conta arquivada continuava aceitando lançamentos novos —
    sem checagem nenhuma do lado do servidor antes desta correção."""
    user, ledger, wallet, _, _, groceries = await _setup(db_session, "tx-archived@example.com")
    await ledger.update_account(user.id, wallet.id, is_active=False)
    transactions = TransactionService(db_session)

    with pytest.raises(ValidationAppError):
        await transactions.record_expense(
            user.id, "Compra depois de arquivar", date(2026, 11, 20), Decimal("50.00"), wallet.id, groceries.id
        )


@pytest.mark.asyncio
async def test_record_income_updates_balances_and_kind(db_session: AsyncSession):
    user, ledger, wallet, _, salary, _ = await _setup(db_session, "tx-a@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_income(
        user.id, "Salário de novembro", date(2026, 11, 30), Decimal("5000.00"), wallet.id, salary.id
    )

    assert transaction.kind == TransactionKind.INCOME
    assert await ledger.get_balance(user.id, wallet.id) == Decimal("5000.00")
    assert await ledger.get_balance(user.id, salary.id) == Decimal("5000.00")


@pytest.mark.asyncio
async def test_monthly_amount_ledger_based_total_is_positive_for_income(db_session: AsyncSession):
    """A perna de receita é lançada com sinal NEGATIVO (ver record_income:
    `PostedLine(income_account_id, -amount, ...)`) porque INCOME é uma conta
    credora. A soma direto do razão (sem filtro de categoria, ver
    TransactionService.monthly_amount) precisa devolver um total POSITIVO
    mesmo assim — regressão da correção de B1 que trocou abs() por soma com
    sinal via normal_balance_sign."""
    user, ledger, wallet, _, salary, _ = await _setup(db_session, "tx-k@example.com")
    transactions = TransactionService(db_session)

    await transactions.record_income(
        user.id, "Salário", date(2026, 11, 5), Decimal("5000.00"), wallet.id, salary.id
    )

    month_income = await transactions.monthly_amount(
        user.id, TransactionKind.INCOME, date(2026, 11, 1), date(2026, 12, 1)
    )
    assert month_income == Decimal("5000.00")


@pytest.mark.asyncio
async def test_record_expense_with_category(db_session: AsyncSession):
    user, ledger, wallet, _, _, groceries = await _setup(db_session, "tx-b@example.com")
    transactions = TransactionService(db_session)

    category = await transactions.create_category(user.id, "Alimentação", CategoryKind.EXPENSE)
    transaction = await transactions.record_expense(
        user.id,
        "Compra no mercado",
        date(2026, 11, 20),
        Decimal("250.00"),
        wallet.id,
        groceries.id,
        category_id=category.id,
    )

    assert transaction.category_id == category.id
    assert await ledger.get_balance(user.id, groceries.id) == Decimal("250.00")
    assert await ledger.get_balance(user.id, wallet.id) == Decimal("-250.00")


@pytest.mark.asyncio
async def test_record_transfer_does_not_touch_income_or_expense(db_session: AsyncSession):
    user, ledger, wallet, savings, _, _ = await _setup(db_session, "tx-c@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_transfer(
        user.id, "Reserva de emergência", date(2026, 11, 20), Decimal("1000.00"), wallet.id, savings.id
    )

    assert transaction.kind == TransactionKind.TRANSFER
    assert transaction.category_id is None
    assert await ledger.get_balance(user.id, wallet.id) == Decimal("-1000.00")
    assert await ledger.get_balance(user.id, savings.id) == Decimal("1000.00")


@pytest.mark.asyncio
async def test_transfer_to_same_account_is_rejected(db_session: AsyncSession):
    user, ledger, wallet, _, _, _ = await _setup(db_session, "tx-d@example.com")
    transactions = TransactionService(db_session)

    with pytest.raises(ValidationAppError):
        await transactions.record_transfer(
            user.id, "Transferência inválida", date(2026, 11, 20), Decimal("10.00"), wallet.id, wallet.id
        )


@pytest.mark.asyncio
async def test_reconcile_marks_transaction_as_reconciled(db_session: AsyncSession):
    user, ledger, wallet, savings, _, _ = await _setup(db_session, "tx-e@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_transfer(
        user.id, "Transferência", date(2026, 11, 20), Decimal("50.00"), wallet.id, savings.id
    )
    assert transaction.is_reconciled is False

    reconciled = await transactions.reconcile(user.id, transaction.id)
    assert reconciled.is_reconciled is True


@pytest.mark.asyncio
async def test_updating_a_reconciled_transaction_is_rejected(db_session: AsyncSession):
    """Regressão A19: editar (valor/data/descrição) uma transação já
    conferida contra o extrato bancário, sem avisar, é a própria falha —
    a tela continuava afirmando que ela bate com o extrato depois de
    mudar o valor."""
    user, ledger, wallet, _, _, groceries = await _setup(db_session, "tx-reconcile-edit@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_expense(
        user.id, "Compra no mercado", date(2026, 11, 20), Decimal("250.00"), wallet.id, groceries.id
    )
    await transactions.reconcile(user.id, transaction.id)

    with pytest.raises(ValidationAppError):
        await transactions.update_transaction(user.id, transaction.id, amount=Decimal("999.00"))

    assert await ledger.get_balance(user.id, groceries.id) == Decimal("250.00")


@pytest.mark.asyncio
async def test_deleting_a_reconciled_transaction_is_rejected(db_session: AsyncSession):
    user, ledger, wallet, _, _, groceries = await _setup(db_session, "tx-reconcile-delete@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_expense(
        user.id, "Compra no mercado", date(2026, 11, 20), Decimal("250.00"), wallet.id, groceries.id
    )
    await transactions.reconcile(user.id, transaction.id)

    with pytest.raises(ValidationAppError):
        await transactions.delete_transaction(user.id, transaction.id)

    assert await ledger.get_balance(user.id, groceries.id) == Decimal("250.00")


@pytest.mark.asyncio
async def test_unreconcile_allows_editing_and_deleting_again(db_session: AsyncSession):
    user, ledger, wallet, _, _, groceries = await _setup(db_session, "tx-unreconcile@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_expense(
        user.id, "Compra no mercado", date(2026, 11, 20), Decimal("250.00"), wallet.id, groceries.id
    )
    await transactions.reconcile(user.id, transaction.id)

    unreconciled = await transactions.unreconcile(user.id, transaction.id)
    assert unreconciled.is_reconciled is False

    updated = await transactions.update_transaction(user.id, transaction.id, amount=Decimal("300.00"))
    assert updated.id == transaction.id
    assert await ledger.get_balance(user.id, groceries.id) == Decimal("300.00")

    await transactions.delete_transaction(user.id, transaction.id)
    with pytest.raises(NotFoundError):
        await transactions.update_transaction(user.id, transaction.id, amount=Decimal("1.00"))


@pytest.mark.asyncio
async def test_update_transaction_fixes_amount_and_description_preserving_balance(db_session: AsyncSession):
    user, ledger, wallet, _, _, groceries = await _setup(db_session, "tx-f@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_expense(
        user.id, "Compra digitada errada", date(2026, 11, 20), Decimal("250.00"), wallet.id, groceries.id
    )

    updated = await transactions.update_transaction(
        user.id, transaction.id, description="Compra corrigida", amount=Decimal("300.00")
    )

    detail = await transactions.get_detail(user.id, updated)
    assert detail.description == "Compra corrigida"
    assert detail.amount == Decimal("300.00")
    # O lançamento continua balanceado: só o módulo do valor em cada linha mudou.
    assert await ledger.get_balance(user.id, groceries.id) == Decimal("300.00")
    assert await ledger.get_balance(user.id, wallet.id) == Decimal("-300.00")


@pytest.mark.asyncio
async def test_update_transaction_rejects_non_positive_amount(db_session: AsyncSession):
    user, _ledger, wallet, _, _, groceries = await _setup(db_session, "tx-g@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_expense(
        user.id, "Compra", date(2026, 11, 20), Decimal("100.00"), wallet.id, groceries.id
    )

    with pytest.raises(ValidationAppError):
        await transactions.update_transaction(user.id, transaction.id, amount=Decimal("0"))


@pytest.mark.asyncio
async def test_update_transaction_rejects_other_users_transaction(db_session: AsyncSession):
    user, _ledger, wallet, _, _, groceries = await _setup(db_session, "tx-h@example.com")
    other_user, _, _, _, _, _ = await _setup(db_session, "tx-h-outro@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_expense(
        user.id, "Compra", date(2026, 11, 20), Decimal("100.00"), wallet.id, groceries.id
    )

    with pytest.raises(ForbiddenError):
        await transactions.update_transaction(other_user.id, transaction.id, description="Invasão")


@pytest.mark.asyncio
async def test_delete_transaction_removes_entry_and_frees_ledger(db_session: AsyncSession):
    user, ledger, wallet, _, _, groceries = await _setup(db_session, "tx-i@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_expense(
        user.id, "Compra duplicada", date(2026, 11, 20), Decimal("80.00"), wallet.id, groceries.id
    )
    deleted_id = transaction.id
    await transactions.delete_transaction(user.id, deleted_id)

    assert await ledger.get_balance(user.id, groceries.id) == Decimal("0")
    assert await ledger.get_balance(user.id, wallet.id) == Decimal("0")

    remaining = await transactions.list_transactions(user.id)
    assert deleted_id not in [t.id for t in remaining]

    with pytest.raises(NotFoundError):
        await transactions.delete_transaction(user.id, deleted_id)


@pytest.mark.asyncio
async def test_delete_transaction_rejects_other_users_transaction(db_session: AsyncSession):
    user, _ledger, wallet, _, _, groceries = await _setup(db_session, "tx-j@example.com")
    other_user, _, _, _, _, _ = await _setup(db_session, "tx-j-outro@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_expense(
        user.id, "Compra", date(2026, 11, 20), Decimal("100.00"), wallet.id, groceries.id
    )

    with pytest.raises(ForbiddenError):
        await transactions.delete_transaction(other_user.id, transaction.id)
