from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ValidationAppError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.cards.domain import InvoiceStatus
from app.modules.cards.service import CardService
from app.modules.identity.service import IdentityService
from app.modules.payments.domain import PaymentTargetType
from app.modules.payments.service import AllocationInput, PaymentService
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.service import TransactionService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    liability = await ledger.create_account(user.id, "Cartão Nubank", AccountType.LIABILITY)
    expense = await ledger.create_account(user.id, "Mercado", AccountType.EXPENSE)
    return user, ledger, liability, expense


@pytest.mark.asyncio
async def test_archived_card_rejects_new_purchase(db_session: AsyncSession):
    """U13: um cartão arquivado não podia continuar aceitando compras novas
    — antes não havia checagem nenhuma do lado do servidor."""
    user, ledger, liability, expense = await _setup(db_session, "card-archived@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(
        user.id, "Nubank", Decimal("2000.00"), closing_day=10, due_day=18, liability_account_id=liability.id
    )
    await cards.update_card(user.id, card.id, is_active=False)

    with pytest.raises(ValidationAppError):
        await cards.register_purchase(
            user.id, card.id, "Compra depois de arquivar", date(2026, 11, 20), Decimal("50.00"), expense.id
        )


@pytest.mark.asyncio
async def test_purchase_recognizes_expense_and_liability_immediately(db_session: AsyncSession):
    user, ledger, liability, expense = await _setup(db_session, "card-a@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(user.id, "Nubank", Decimal("2000.00"), closing_day=10, due_day=18, liability_account_id=liability.id)
    await cards.register_purchase(
        user.id, card.id, "Compra no mercado", date(2026, 11, 20), Decimal("300.00"), expense.id
    )

    assert await ledger.get_balance(user.id, expense.id) == Decimal("300.00")
    assert await ledger.get_balance(user.id, liability.id) == Decimal("300.00")


@pytest.mark.asyncio
async def test_available_limit_decreases_with_pending_installments(db_session: AsyncSession):
    user, ledger, liability, expense = await _setup(db_session, "card-b@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id)
    await cards.register_purchase(
        user.id, card.id, "Compra parcelada", date(2026, 11, 5), Decimal("400.00"), expense.id, installments_count=4
    )

    available = await cards.available_limit(user.id, card.id)
    assert available == Decimal("600.00")


@pytest.mark.asyncio
async def test_purchase_exceeding_available_limit_is_rejected(db_session: AsyncSession):
    user, ledger, liability, expense = await _setup(db_session, "card-c@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(user.id, "Nubank", Decimal("100.00"), closing_day=10, due_day=18, liability_account_id=liability.id)

    with pytest.raises(ValidationAppError):
        await cards.register_purchase(
            user.id, card.id, "Compra cara", date(2026, 11, 5), Decimal("150.00"), expense.id
        )


@pytest.mark.asyncio
async def test_installments_are_grouped_into_monthly_invoices(db_session: AsyncSession):
    user, ledger, liability, expense = await _setup(db_session, "card-d@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(user.id, "Nubank", Decimal("1000.00"), closing_day=15, due_day=22, liability_account_id=liability.id)
    await cards.register_purchase(
        user.id, card.id, "Compra em 3x", date(2026, 11, 10), Decimal("300.00"), expense.id, installments_count=3
    )

    invoices = await cards.list_invoices(user.id, card.id)
    assert [i.closing_date for i in invoices] == [date(2026, 11, 15), date(2026, 12, 15), date(2027, 1, 15)]
    for invoice in invoices:
        outstanding = await cards.invoice_outstanding_amount(user.id, invoice.id)
        assert outstanding == Decimal("100.00")


@pytest.mark.asyncio
async def test_reverse_purchase_undoes_ledger_and_frees_limit(db_session: AsyncSession):
    user, ledger, liability, expense = await _setup(db_session, "card-e@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(user.id, "Nubank", Decimal("500.00"), closing_day=10, due_day=18, liability_account_id=liability.id)
    purchase = await cards.register_purchase(
        user.id, card.id, "Compra estornada", date(2026, 11, 5), Decimal("200.00"), expense.id
    )

    await cards.reverse_purchase(user.id, purchase.id)

    assert await ledger.get_balance(user.id, expense.id) == Decimal("0.00")
    assert await ledger.get_balance(user.id, liability.id) == Decimal("0.00")
    assert await cards.available_limit(user.id, card.id) == Decimal("500.00")


@pytest.mark.asyncio
async def test_reverse_already_reversed_purchase_is_rejected(db_session: AsyncSession):
    user, ledger, liability, expense = await _setup(db_session, "card-f@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(user.id, "Nubank", Decimal("500.00"), closing_day=10, due_day=18, liability_account_id=liability.id)
    purchase = await cards.register_purchase(
        user.id, card.id, "Compra única", date(2026, 11, 5), Decimal("50.00"), expense.id
    )
    await cards.reverse_purchase(user.id, purchase.id)

    with pytest.raises(ValidationAppError):
        await cards.reverse_purchase(user.id, purchase.id)


@pytest.mark.asyncio
async def test_list_invoice_installments_includes_purchase_description(db_session: AsyncSession):
    user, ledger, liability, expense = await _setup(db_session, "card-g@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id)
    await cards.register_purchase(
        user.id, card.id, "Notebook Dell", date(2026, 11, 5), Decimal("300.00"), expense.id, installments_count=3
    )

    invoices = await cards.list_invoices(user.id, card.id)
    details = await cards.list_invoice_installments(user.id, invoices[0].id)

    assert len(details) == 1
    assert details[0].purchase_description == "Notebook Dell"
    assert details[0].installment.installment_number == 1


@pytest.mark.asyncio
async def test_card_overview_reports_current_and_next_invoice(db_session: AsyncSession):
    user, ledger, liability, expense = await _setup(db_session, "card-h@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id)
    await cards.register_purchase(
        user.id, card.id, "Compra em 3x", date(2026, 11, 5), Decimal("300.00"), expense.id, installments_count=3
    )

    overview = await cards.get_card_overview(user.id, card.id)

    assert overview.current_invoice is not None
    assert overview.current_invoice_outstanding == Decimal("100.00")
    assert overview.future_installments_total == Decimal("200.00")
    assert overview.next_invoice_total == Decimal("100.00")
    assert overview.available_limit == Decimal("700.00")


@pytest.mark.asyncio
async def test_card_overview_without_purchases_has_no_current_invoice(db_session: AsyncSession):
    user, ledger, liability, expense = await _setup(db_session, "card-i@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id)
    overview = await cards.get_card_overview(user.id, card.id)

    assert overview.current_invoice is None
    assert overview.available_limit == Decimal("1000.00")


@pytest.mark.asyncio
async def test_card_overview_skips_zero_balance_invoice_after_reversing_its_only_purchase(
    db_session: AsyncSession,
):
    """A4: estornar a única compra de uma fatura zera seu saldo mas não a
    marca como PAID — sem pular faturas sem saldo devedor ao escolher "a
    fatura atual", essa fatura de R$ 0 ficava presa como atual para
    sempre, escondendo a fatura seguinte (que tem saldo de verdade)."""
    user, ledger, liability, expense = await _setup(db_session, "card-k@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id)
    purchase = await cards.register_purchase(
        user.id, card.id, "Compra que será estornada", date(2026, 11, 5), Decimal("150.00"), expense.id
    )
    await cards.register_purchase(
        user.id, card.id, "Compra no ciclo seguinte", date(2026, 12, 5), Decimal("80.00"), expense.id
    )
    await cards.reverse_purchase(user.id, purchase.id)

    overview = await cards.get_card_overview(user.id, card.id)

    assert overview.current_invoice is not None
    assert overview.current_invoice_outstanding == Decimal("80.00")
    assert overview.next_invoice_total == Decimal("0.00")


@pytest.mark.asyncio
async def test_update_card_changes_limit_and_days(db_session: AsyncSession):
    user, _ledger, liability, _expense = await _setup(db_session, "card-j@example.com")
    cards = CardService(db_session)
    card = await cards.create_card(user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id)

    updated = await cards.update_card(user.id, card.id, name="Nubank Platinum", credit_limit=Decimal("2000.00"))

    assert updated.name == "Nubank Platinum"
    assert updated.credit_limit == Decimal("2000.00")
    assert updated.closing_day == 10
    assert updated.due_day == 18


@pytest.mark.asyncio
async def test_update_card_rejects_invalid_day_range(db_session: AsyncSession):
    user, _ledger, liability, _expense = await _setup(db_session, "card-k@example.com")
    cards = CardService(db_session)
    card = await cards.create_card(user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id)

    with pytest.raises(ValidationAppError):
        await cards.update_card(user.id, card.id, closing_day=31)


@pytest.mark.asyncio
async def test_changing_closing_day_realigns_open_invoice_instead_of_duplicating_it(
    db_session: AsyncSession,
):
    """A20: mudar o dia de fechamento de 28 para 27, com uma compra antes e
    outra depois da mudança, não pode abrir DUAS faturas (uma fechando em
    27/12 pela regra nova, outra presa em 28/12 pela regra velha) — a
    compra feita antes da mudança precisa acabar na MESMA fatura, já
    realinhada para a data de fechamento nova."""
    user, ledger, liability, expense = await _setup(db_session, "card-l@example.com")
    cards = CardService(db_session)

    card = await cards.create_card(
        user.id, "Nubank", Decimal("2000.00"), closing_day=28, due_day=5, liability_account_id=liability.id
    )
    await cards.register_purchase(
        user.id, card.id, "Compra antes da mudança", date(2026, 12, 5), Decimal("100.00"), expense.id
    )

    await cards.update_card(user.id, card.id, closing_day=27)

    await cards.register_purchase(
        user.id, card.id, "Compra depois da mudança", date(2026, 12, 10), Decimal("50.00"), expense.id
    )

    invoices = await cards.list_invoices(user.id, card.id)
    assert len(invoices) == 1
    invoice = invoices[0]
    assert invoice.closing_date == date(2026, 12, 27)
    assert invoice.due_date == date(2027, 1, 5)
    assert await cards.invoice_outstanding_amount(user.id, invoice.id) == Decimal("150.00")

    details = await cards.list_invoice_installments(user.id, invoice.id)
    assert {d.installment.due_date for d in details} == {date(2027, 1, 5)}


@pytest.mark.asyncio
async def test_delete_card_without_purchases_succeeds(db_session: AsyncSession):
    user, _ledger, liability, _expense = await _setup(db_session, "card-l@example.com")
    cards = CardService(db_session)
    card = await cards.create_card(user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id)

    await cards.delete_card(user.id, card.id)

    remaining = await cards.list_cards(user.id)
    assert card.id not in [c.id for c in remaining]


@pytest.mark.asyncio
async def test_delete_card_with_purchases_is_blocked(db_session: AsyncSession):
    user, _ledger, liability, expense = await _setup(db_session, "card-m@example.com")
    cards = CardService(db_session)
    card = await cards.create_card(user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id)
    await cards.register_purchase(user.id, card.id, "Compra", date(2026, 11, 5), Decimal("100.00"), expense.id)

    with pytest.raises(ConflictError):
        await cards.delete_card(user.id, card.id)


@pytest.mark.asyncio
async def test_card_purchase_counts_toward_monthly_expense_total(db_session: AsyncSession):
    """Regressão crítica: compra de cartão posta um JournalEntry mas nunca
    cria uma Transaction — um agregado que parta só de `transactions`
    (como fazia TransactionRepository.sum_amount antes desta correção)
    ignora esse gasto por completo, fazendo o painel/alertas/previsão
    mostrarem despesa zerada mesmo com gasto real no cartão."""
    user, ledger, liability, expense = await _setup(db_session, "card-n@example.com")
    cards = CardService(db_session)
    transactions = TransactionService(db_session)

    card = await cards.create_card(
        user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id
    )
    await cards.register_purchase(user.id, card.id, "Compra no mercado", date(2026, 11, 5), Decimal("300.00"), expense.id)

    month_expense = await transactions.monthly_amount(
        user.id, TransactionKind.EXPENSE, date(2026, 11, 1), date(2026, 12, 1)
    )
    assert month_expense == Decimal("300.00")


@pytest.mark.asyncio
async def test_reversed_card_purchase_nets_to_zero_in_monthly_expense(db_session: AsyncSession):
    """Regressão crítica: a primeira versão da correção de B1 somava
    `func.abs(JournalLine.amount)`, e um estorno (sinal invertido) ENGROSSAVA
    o total em vez de anulá-lo — uma compra de R$300 estornada virava
    R$600 de despesa do mês, em vez de R$0. A soma precisa ser COM SINAL."""
    user, ledger, liability, expense = await _setup(db_session, "card-o@example.com")
    cards = CardService(db_session)
    transactions = TransactionService(db_session)

    card = await cards.create_card(
        user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id
    )
    purchase = await cards.register_purchase(
        user.id, card.id, "Compra cancelada", date(2026, 11, 5), Decimal("300.00"), expense.id
    )
    await cards.reverse_purchase(user.id, purchase.id)

    month_expense = await transactions.monthly_amount(
        user.id, TransactionKind.EXPENSE, date(2026, 11, 1), date(2026, 12, 1)
    )
    assert month_expense == Decimal("0")


@pytest.mark.asyncio
async def test_purchase_after_paying_invoice_reopens_it(db_session: AsyncSession):
    """Regressão B15: pagar a fatura aberta e comprar de novo no mesmo
    ciclo anexava a parcela nova a uma fatura já `PAID` sem reabri-la — a
    parcela ficava pendente dentro de uma fatura que nenhuma tela trata
    como "atual", e pagar de novo respondia "Fatura já paga."."""
    user, ledger, liability, expense = await _setup(db_session, "card-p@example.com")
    cash = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    cards = CardService(db_session)
    payments = PaymentService(db_session)

    card = await cards.create_card(
        user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id
    )
    first_purchase = await cards.register_purchase(
        user.id, card.id, "Primeira compra", date(2026, 11, 5), Decimal("100.00"), expense.id
    )
    overview = await cards.get_card_overview(user.id, card.id)
    invoice_id = overview.current_invoice.id

    # BL-04: mark_invoice_paid agora exige o id de um Payment real (ver
    # CardInstallment.paid_by_payment_id) — passa pelo fluxo de verdade em
    # vez de chamar o método do módulo direto com um id inventado.
    await payments.register_payment(
        user.id, "Pagamento de fatura", date(2026, 11, 10), cash.id,
        [AllocationInput(target_type=PaymentTargetType.INVOICE, target_id=invoice_id, amount=Decimal("100.00"))],
    )
    paid_invoice = await cards.get_invoice(user.id, invoice_id)
    assert paid_invoice.status == InvoiceStatus.PAID

    # Compra nova no MESMO ciclo (mesma data de fechamento) da fatura já paga.
    await cards.register_purchase(
        user.id, card.id, "Segunda compra", date(2026, 11, 7), Decimal("70.00"), expense.id
    )

    reopened_invoice = await cards.get_invoice(user.id, invoice_id)
    assert reopened_invoice.status == InvoiceStatus.OPEN
    assert await cards.invoice_outstanding_amount(user.id, invoice_id) == Decimal("70.00")

    # Pagar de novo deve funcionar — não pode recusar com "Fatura já paga.".
    await payments.register_payment(
        user.id, "Pagamento de fatura", date(2026, 11, 20), cash.id,
        [AllocationInput(target_type=PaymentTargetType.INVOICE, target_id=invoice_id, amount=Decimal("70.00"))],
    )
    final_invoice = await cards.get_invoice(user.id, invoice_id)
    assert final_invoice.status == InvoiceStatus.PAID
    _ = first_purchase


@pytest.mark.asyncio
async def test_create_card_rejects_non_liability_account(db_session: AsyncSession):
    """Regressão B3: a tela pré-selecionava qualquer conta (normalmente
    "Carteira", um ativo) como passivo do cartão — toda compra passava a
    debitar essa conta na hora, deixando o passivo do cartão sempre em
    zero. O backend precisa recusar isso independente do que a tela mande."""
    user, _ledger, _liability, expense = await _setup(db_session, "card-q@example.com")
    cards = CardService(db_session)

    with pytest.raises(ValidationAppError):
        await cards.create_card(
            user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=expense.id
        )
