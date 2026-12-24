from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.cards.domain import InvoiceStatus
from app.modules.cards.service import CardService
from app.modules.debts.domain import DebtStatus
from app.modules.debts.service import DebtService
from app.modules.identity.service import IdentityService
from app.modules.obligations.domain import ObligationStatus
from app.modules.obligations.service import ObligationService
from app.modules.payments.domain import PaymentTargetType
from app.modules.payments.service import AllocationInput, PaymentService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    cash = await ledger.create_account(user.id, "Conta corrente", AccountType.ASSET)
    return user, ledger, cash


@pytest.mark.asyncio
async def test_paying_obligation_in_full_settles_it_and_moves_cash(db_session: AsyncSession):
    user, ledger, cash = await _setup(db_session, "pay-a@example.com")
    expense = await ledger.create_account(user.id, "Aluguel", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)

    obligations = ObligationService(db_session)
    obligation = await obligations.create_obligation(
        user.id, "Aluguel", Decimal("1200.00"), date(2026, 11, 30), expense.id, liability.id
    )

    payments = PaymentService(db_session)
    await payments.register_payment(
        user.id,
        "Pagamento do aluguel",
        date(2026, 11, 30),
        cash.id,
        [AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("1200.00"))],
    )

    assert await ledger.get_balance(user.id, cash.id) == Decimal("-1200.00")
    assert await ledger.get_balance(user.id, liability.id) == Decimal("0.00")
    assert await ledger.get_balance(user.id, expense.id) == Decimal("1200.00")

    obligation = await obligations.get_obligation(user.id, obligation.id)
    assert obligation.status == ObligationStatus.PAID


@pytest.mark.asyncio
async def test_paying_obligation_twice_is_rejected(db_session: AsyncSession):
    user, ledger, cash = await _setup(db_session, "pay-b@example.com")
    expense = await ledger.create_account(user.id, "Luz", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)

    obligations = ObligationService(db_session)
    obligation = await obligations.create_obligation(
        user.id, "Luz", Decimal("200.00"), date(2026, 11, 30), expense.id, liability.id
    )

    payments = PaymentService(db_session)
    await payments.register_payment(
        user.id,
        "Pagamento da luz",
        date(2026, 11, 30),
        cash.id,
        [AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("200.00"))],
    )

    with pytest.raises(ValidationAppError):
        await payments.register_payment(
            user.id,
            "Pagamento duplicado",
            date(2026, 12, 1),
            cash.id,
            [AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("200.00"))],
        )


@pytest.mark.asyncio
async def test_overpaying_obligation_is_rejected(db_session: AsyncSession):
    user, ledger, cash = await _setup(db_session, "pay-c@example.com")
    expense = await ledger.create_account(user.id, "Internet", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)

    obligations = ObligationService(db_session)
    obligation = await obligations.create_obligation(
        user.id, "Internet", Decimal("100.00"), date(2026, 11, 30), expense.id, liability.id
    )

    payments = PaymentService(db_session)
    with pytest.raises(ValidationAppError):
        await payments.register_payment(
            user.id,
            "Pagamento maior que o devido",
            date(2026, 11, 30),
            cash.id,
            [AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("150.00"))],
        )


@pytest.mark.asyncio
async def test_paying_debt_installment_splits_principal_and_interest(db_session: AsyncSession):
    user, ledger, cash = await _setup(db_session, "pay-d@example.com")
    debt_liability = await ledger.create_account(user.id, "Empréstimo", AccountType.LIABILITY)
    interest_expense = await ledger.create_account(user.id, "Juros pagos", AccountType.EXPENSE)

    debts = DebtService(db_session)
    debt = await debts.create_debt(
        user.id,
        "Empréstimo com juros",
        Decimal("900.00"),
        3,
        date(2026, 12, 1),
        cash.id,
        debt_liability.id,
        total_interest=Decimal("90.00"),
        interest_expense_account_id=interest_expense.id,
    )
    installments = await debts.list_installments(user.id, debt.id)
    first = installments[0]
    total_due = first.principal_component + first.interest_component

    cash_balance_before = await ledger.get_balance(user.id, cash.id)

    payments = PaymentService(db_session)
    await payments.register_payment(
        user.id,
        "Pagamento da 1a parcela",
        date(2026, 12, 1),
        cash.id,
        [AllocationInput(PaymentTargetType.DEBT_INSTALLMENT, first.id, total_due)],
    )

    assert await ledger.get_balance(user.id, cash.id) == cash_balance_before - total_due
    assert await ledger.get_balance(user.id, interest_expense.id) == first.interest_component
    assert await ledger.get_balance(user.id, debt_liability.id) == Decimal("900.00") - first.principal_component


@pytest.mark.asyncio
async def test_paying_all_debt_installments_settles_the_debt(db_session: AsyncSession):
    user, ledger, cash = await _setup(db_session, "pay-e@example.com")
    debt_liability = await ledger.create_account(user.id, "Empréstimo curto", AccountType.LIABILITY)

    debts = DebtService(db_session)
    debt = await debts.create_debt(
        user.id, "Empréstimo curto", Decimal("200.00"), 2, date(2026, 12, 1), cash.id, debt_liability.id
    )
    installments = await debts.list_installments(user.id, debt.id)

    payments = PaymentService(db_session)
    for installment in installments:
        await payments.register_payment(
            user.id,
            f"Pagamento parcela {installment.installment_number}",
            installment.due_date,
            cash.id,
            [AllocationInput(PaymentTargetType.DEBT_INSTALLMENT, installment.id, installment.principal_component)],
        )

    debt = await debts.get_debt(user.id, debt.id)
    assert debt.status == DebtStatus.SETTLED
    assert await ledger.get_balance(user.id, debt_liability.id) == Decimal("0.00")


@pytest.mark.asyncio
async def test_paying_invoice_settles_all_its_installments(db_session: AsyncSession):
    user, ledger, cash = await _setup(db_session, "pay-f@example.com")
    card_liability = await ledger.create_account(user.id, "Cartão", AccountType.LIABILITY)
    expense = await ledger.create_account(user.id, "Compras", AccountType.EXPENSE)

    cards = CardService(db_session)
    card = await cards.create_card(
        user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=card_liability.id
    )
    await cards.register_purchase(
        user.id, card.id, "Compra única", date(2026, 11, 5), Decimal("250.00"), expense.id
    )
    invoices = await cards.list_invoices(user.id, card.id)
    invoice = invoices[0]
    outstanding = await cards.invoice_outstanding_amount(user.id, invoice.id)

    payments = PaymentService(db_session)
    await payments.register_payment(
        user.id,
        "Pagamento da fatura",
        invoice.due_date,
        cash.id,
        [AllocationInput(PaymentTargetType.INVOICE, invoice.id, outstanding)],
    )

    invoice = await cards.get_invoice(user.id, invoice.id)
    assert invoice.status == InvoiceStatus.PAID
    assert await ledger.get_balance(user.id, card_liability.id) == Decimal("0.00")
    assert await cards.available_limit(user.id, card.id) == Decimal("1000.00")


@pytest.mark.asyncio
async def test_single_payment_can_allocate_across_multiple_targets(db_session: AsyncSession):
    user, ledger, cash = await _setup(db_session, "pay-g@example.com")
    expense_a = await ledger.create_account(user.id, "Água", AccountType.EXPENSE)
    liability_a = await ledger.create_account(user.id, "Contas a pagar A", AccountType.LIABILITY)
    expense_b = await ledger.create_account(user.id, "Gás", AccountType.EXPENSE)
    liability_b = await ledger.create_account(user.id, "Contas a pagar B", AccountType.LIABILITY)

    obligations = ObligationService(db_session)
    water = await obligations.create_obligation(
        user.id, "Água", Decimal("80.00"), date(2026, 11, 30), expense_a.id, liability_a.id
    )
    gas = await obligations.create_obligation(
        user.id, "Gás", Decimal("45.00"), date(2026, 11, 30), expense_b.id, liability_b.id
    )

    payments = PaymentService(db_session)
    payment = await payments.register_payment(
        user.id,
        "Pagamento combinado",
        date(2026, 11, 30),
        cash.id,
        [
            AllocationInput(PaymentTargetType.OBLIGATION, water.id, Decimal("80.00")),
            AllocationInput(PaymentTargetType.OBLIGATION, gas.id, Decimal("45.00")),
        ],
    )

    assert payment.total_amount == Decimal("125.00")
    assert await ledger.get_balance(user.id, cash.id) == Decimal("-125.00")
    water = await obligations.get_obligation(user.id, water.id)
    gas = await obligations.get_obligation(user.id, gas.id)
    assert water.status == ObligationStatus.PAID
    assert gas.status == ObligationStatus.PAID


@pytest.mark.asyncio
async def test_register_payment_rejects_non_asset_source_account(db_session: AsyncSession):
    """Regressão B3: a tela de "Pagar fatura" oferecia qualquer conta como
    origem do pagamento, inclusive passivos/despesas/receitas — o backend
    precisa recusar uma origem que não seja dinheiro de verdade (ativo)."""
    user, ledger, _cash = await _setup(db_session, "pay-e@example.com")
    expense = await ledger.create_account(user.id, "Aluguel", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)

    obligations = ObligationService(db_session)
    obligation = await obligations.create_obligation(
        user.id, "Aluguel", Decimal("1200.00"), date(2026, 11, 30), expense.id, liability.id
    )

    payments = PaymentService(db_session)
    with pytest.raises(ValidationAppError):
        await payments.register_payment(
            user.id,
            "Pagamento indevido",
            date(2026, 11, 30),
            expense.id,
            [AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("1200.00"))],
        )


@pytest.mark.asyncio
async def test_list_payments_paginates_by_paid_on_keyset_cursor(db_session: AsyncSession):
    """D4: list_payments baixava o histórico inteiro de uma vez — agora
    aceita um cursor por keyset (paid_on, id), igual a transactions."""
    user, ledger, cash = await _setup(db_session, "pay-f@example.com")
    expense = await ledger.create_account(user.id, "Contas", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)
    obligations = ObligationService(db_session)
    payments = PaymentService(db_session)

    for day in range(1, 4):
        obligation = await obligations.create_obligation(
            user.id, f"Conta dia {day}", Decimal("50.00"), date(2026, 11, day), expense.id, liability.id
        )
        await payments.register_payment(
            user.id,
            f"Pagamento dia {day}",
            date(2026, 11, day),
            cash.id,
            [AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("50.00"))],
        )

    first_page = await payments.list_payments(user.id, limit=2)
    assert [p.description for p in first_page] == ["Pagamento dia 3", "Pagamento dia 2"]

    cursor = (first_page[-1].paid_on, first_page[-1].id)
    second_page = await payments.list_payments(user.id, before=cursor, limit=2)
    assert [p.description for p in second_page] == ["Pagamento dia 1"]


@pytest.mark.asyncio
async def test_reverse_payment_reverts_obligation_to_pending(db_session: AsyncSession):
    """BL-04: um pagamento registrado com o alvo/valor errado precisa ter
    como ser desfeito."""
    user, ledger, cash = await _setup(db_session, "reverse-a@example.com")
    expense = await ledger.create_account(user.id, "Aluguel", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)

    obligations = ObligationService(db_session)
    obligation = await obligations.create_obligation(
        user.id, "Aluguel", Decimal("1200.00"), date(2026, 11, 30), expense.id, liability.id
    )

    payments = PaymentService(db_session)
    payment = await payments.register_payment(
        user.id,
        "Pagamento do aluguel",
        date(2026, 11, 30),
        cash.id,
        [AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("1200.00"))],
    )

    reversed_payment = await payments.reverse_payment(user.id, payment.id)
    assert reversed_payment.reversed_at is not None

    obligation = await obligations.get_obligation(user.id, obligation.id)
    assert obligation.status == ObligationStatus.PENDING
    assert await ledger.get_balance(user.id, cash.id) == Decimal("0.00")
    assert await ledger.get_balance(user.id, liability.id) == Decimal("1200.00")

    # Pode ser paga de novo depois do estorno.
    await payments.register_payment(
        user.id,
        "Pagamento do aluguel (de novo)",
        date(2026, 12, 1),
        cash.id,
        [AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("1200.00"))],
    )
    obligation = await obligations.get_obligation(user.id, obligation.id)
    assert obligation.status == ObligationStatus.PAID


@pytest.mark.asyncio
async def test_reverse_payment_twice_is_rejected(db_session: AsyncSession):
    user, ledger, cash = await _setup(db_session, "reverse-b@example.com")
    expense = await ledger.create_account(user.id, "Luz", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)

    obligations = ObligationService(db_session)
    obligation = await obligations.create_obligation(
        user.id, "Luz", Decimal("200.00"), date(2026, 11, 30), expense.id, liability.id
    )

    payments = PaymentService(db_session)
    payment = await payments.register_payment(
        user.id,
        "Pagamento da luz",
        date(2026, 11, 30),
        cash.id,
        [AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("200.00"))],
    )
    await payments.reverse_payment(user.id, payment.id)

    with pytest.raises(ValidationAppError):
        await payments.reverse_payment(user.id, payment.id)


@pytest.mark.asyncio
async def test_reverse_payment_reverts_debt_installment_to_pending(db_session: AsyncSession):
    user, ledger, cash = await _setup(db_session, "reverse-c@example.com")
    debt_liability = await ledger.create_account(user.id, "Empréstimo", AccountType.LIABILITY)

    debts = DebtService(db_session)
    debt = await debts.create_debt(
        user.id, "Empréstimo curto", Decimal("200.00"), 2, date(2026, 12, 1), cash.id, debt_liability.id
    )
    installments = await debts.list_installments(user.id, debt.id)
    first = installments[0]

    payments = PaymentService(db_session)
    payment = await payments.register_payment(
        user.id,
        "Pagamento parcela 1",
        date(2026, 12, 1),
        cash.id,
        [AllocationInput(PaymentTargetType.DEBT_INSTALLMENT, first.id, first.principal_component)],
    )

    await payments.reverse_payment(user.id, payment.id)

    first = await debts.get_installment(user.id, first.id)
    assert first.status.value == "pending"
    debt = await debts.get_debt(user.id, debt.id)
    assert debt.status == DebtStatus.ACTIVE


@pytest.mark.asyncio
async def test_reverse_payment_reopens_invoice_and_only_its_own_installments(db_session: AsyncSession):
    """BL-04: estornar um pagamento só pode devolver a pendente as
    parcelas que ESTE pagamento quitou — uma fatura reaberta por uma
    compra nova (B15) pode acumular parcelas de pagamentos diferentes."""
    user, ledger, cash = await _setup(db_session, "reverse-d@example.com")
    card_liability = await ledger.create_account(user.id, "Cartão", AccountType.LIABILITY)
    expense = await ledger.create_account(user.id, "Compras", AccountType.EXPENSE)

    cards = CardService(db_session)
    card = await cards.create_card(
        user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=card_liability.id
    )
    await cards.register_purchase(user.id, card.id, "Compra 1", date(2026, 11, 5), Decimal("100.00"), expense.id)
    invoice = (await cards.list_invoices(user.id, card.id))[0]

    payments = PaymentService(db_session)
    first_payment = await payments.register_payment(
        user.id, "Pagamento 1", date(2026, 11, 6), cash.id,
        [AllocationInput(PaymentTargetType.INVOICE, invoice.id, Decimal("100.00"))],
    )
    invoice = await cards.get_invoice(user.id, invoice.id)
    assert invoice.status == InvoiceStatus.PAID

    # Reabre a fatura e paga a parcela nova com um SEGUNDO pagamento.
    await cards.register_purchase(user.id, card.id, "Compra 2", date(2026, 11, 7), Decimal("70.00"), expense.id)
    second_payment = await payments.register_payment(
        user.id, "Pagamento 2", date(2026, 11, 8), cash.id,
        [AllocationInput(PaymentTargetType.INVOICE, invoice.id, Decimal("70.00"))],
    )
    invoice = await cards.get_invoice(user.id, invoice.id)
    assert invoice.status == InvoiceStatus.PAID

    # Estornar o PRIMEIRO pagamento não pode reverter a parcela quitada
    # pelo segundo.
    await payments.reverse_payment(user.id, first_payment.id)
    invoice = await cards.get_invoice(user.id, invoice.id)
    assert invoice.status == InvoiceStatus.OPEN
    assert await cards.invoice_outstanding_amount(user.id, invoice.id) == Decimal("100.00")
    _ = second_payment


@pytest.mark.asyncio
async def test_canceling_debt_without_paid_installments_reverses_contracting_entry(db_session: AsyncSession):
    """BL-04: uma dívida cadastrada com o valor errado precisa ter conserto."""
    user, ledger, cash = await _setup(db_session, "cancel-debt-a@example.com")
    debt_liability = await ledger.create_account(user.id, "Empréstimo", AccountType.LIABILITY)

    debts = DebtService(db_session)
    debt = await debts.create_debt(
        user.id, "Empréstimo errado", Decimal("5000.00"), 10, date(2026, 12, 1), cash.id, debt_liability.id
    )
    assert await ledger.get_balance(user.id, cash.id) == Decimal("5000.00")

    canceled = await debts.cancel(user.id, debt.id)
    assert canceled.status == DebtStatus.CANCELED
    assert await ledger.get_balance(user.id, cash.id) == Decimal("0.00")
    assert await ledger.get_balance(user.id, debt_liability.id) == Decimal("0.00")

    installments = await debts.list_installments(user.id, debt.id)
    assert all(i.status.value == "canceled" for i in installments)


@pytest.mark.asyncio
async def test_canceling_debt_with_a_paid_installment_is_rejected(db_session: AsyncSession):
    user, ledger, cash = await _setup(db_session, "cancel-debt-b@example.com")
    debt_liability = await ledger.create_account(user.id, "Empréstimo", AccountType.LIABILITY)

    debts = DebtService(db_session)
    debt = await debts.create_debt(
        user.id, "Empréstimo", Decimal("200.00"), 2, date(2026, 12, 1), cash.id, debt_liability.id
    )
    first = (await debts.list_installments(user.id, debt.id))[0]

    payments = PaymentService(db_session)
    await payments.register_payment(
        user.id, "Pagamento parcela 1", date(2026, 12, 1), cash.id,
        [AllocationInput(PaymentTargetType.DEBT_INSTALLMENT, first.id, first.principal_component)],
    )

    with pytest.raises(ValidationAppError):
        await debts.cancel(user.id, debt.id)
