from datetime import date

from app.modules.cards.domain import (
    InvoiceStatus,
    cycle_for_date,
    effective_invoice_status,
    installment_cycles,
    next_cycle,
    period_start_for,
)


def test_purchase_before_closing_day_belongs_to_current_cycle():
    # due_day (22) > closing_day (15): vencimento no MESMO mês do fechamento
    # — fecha 15/11, vence 22/11 (não 22/12; essa era a regra errada que
    # atrasava todo vencimento em um mês quando due_day > closing_day).
    cycle = cycle_for_date(date(2026, 11, 10), closing_day=15, due_day=22)
    assert cycle.closing_date == date(2026, 11, 15)
    assert cycle.due_date == date(2026, 11, 22)


def test_purchase_after_closing_day_belongs_to_next_cycle():
    cycle = cycle_for_date(date(2026, 11, 20), closing_day=15, due_day=22)
    assert cycle.closing_date == date(2026, 12, 15)
    assert cycle.due_date == date(2026, 12, 22)


def test_due_day_before_closing_day_falls_in_next_month():
    # due_day (5) <= closing_day (25): vencimento no mês SEGUINTE ao
    # fechamento — fecha 25/11, vence 05/12. Esse é o único caso em que o
    # avanço de mês é correto.
    cycle = cycle_for_date(date(2026, 11, 10), closing_day=25, due_day=5)
    assert cycle.closing_date == date(2026, 11, 25)
    assert cycle.due_date == date(2026, 12, 5)


def test_next_cycle_advances_one_month():
    cycle = cycle_for_date(date(2026, 11, 10), closing_day=15, due_day=22)
    following = next_cycle(cycle, closing_day=15, due_day=22)
    assert following.closing_date == date(2026, 12, 15)
    assert following.due_date == date(2026, 12, 22)


def test_installment_cycles_produce_one_cycle_per_installment():
    cycles = installment_cycles(date(2026, 11, 10), closing_day=15, due_day=22, count=3)
    assert [c.closing_date for c in cycles] == [date(2026, 11, 15), date(2026, 12, 15), date(2027, 1, 15)]
    assert [c.due_date for c in cycles] == [date(2026, 11, 22), date(2026, 12, 22), date(2027, 1, 22)]


def test_period_start_is_day_after_previous_closing():
    assert period_start_for(date(2026, 11, 15), closing_day=15) == date(2026, 10, 16)


def test_open_invoice_becomes_closed_after_closing_date():
    status = effective_invoice_status(InvoiceStatus.OPEN, date(2026, 11, 15), today=date(2026, 11, 16))
    assert status == InvoiceStatus.CLOSED


def test_open_invoice_stays_open_before_closing_date():
    status = effective_invoice_status(InvoiceStatus.OPEN, date(2026, 11, 15), today=date(2026, 11, 10))
    assert status == InvoiceStatus.OPEN


def test_open_invoice_stays_open_on_closing_day_itself():
    # No PRÓPRIO dia do fechamento, cycle_for_date ainda aceita compras
    # nesse ciclo (reference.day > closing_day é falso quando são iguais)
    # — a fatura não pode virar CLOSED antes do dia acabar.
    status = effective_invoice_status(InvoiceStatus.OPEN, date(2026, 11, 15), today=date(2026, 11, 15))
    assert status == InvoiceStatus.OPEN


def test_paid_invoice_status_is_not_overridden():
    status = effective_invoice_status(InvoiceStatus.PAID, date(2026, 11, 15), today=date(2026, 12, 1))
    assert status == InvoiceStatus.PAID
