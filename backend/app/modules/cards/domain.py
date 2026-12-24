from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum

from app.core.dates import add_months, with_day


class InvoiceStatus(str, Enum):
    OPEN = "open"
    CLOSED = "closed"
    PAID = "paid"


class CardInstallmentStatus(str, Enum):
    PENDING = "pending"
    PAID = "paid"
    CANCELED = "canceled"


@dataclass(frozen=True)
class BillingCycle:
    closing_date: date
    due_date: date


def _due_date_for_closing(closing_date: date, closing_day: int, due_day: int) -> date:
    """O vencimento só cai no mês SEGUINTE ao fechamento quando o dia de
    vencimento vem antes (ou no mesmo dia) do dia de fechamento dentro do
    calendário — ex.: fecha dia 25, vence dia 5 (do mês seguinte). Quando o
    vencimento vem depois do fechamento no mesmo mês civil (o caso mais
    comum: fecha dia 10, vence dia 18), o vencimento é no MESMO mês do
    fechamento. A versão antiga somava sempre +1 mês incondicionalmente,
    atrasando o vencimento em um mês inteiro sempre que due_day > closing_day."""
    base = closing_date if due_day > closing_day else add_months(closing_date, 1)
    return with_day(base.year, base.month, due_day)


def cycle_for_date(reference: date, closing_day: int, due_day: int) -> BillingCycle:
    """Ciclo de fatura (fechamento e vencimento) ao qual 'reference' pertence."""
    closing_date = with_day(reference.year, reference.month, closing_day)
    if reference.day > closing_day:
        next_month = add_months(closing_date, 1)
        closing_date = with_day(next_month.year, next_month.month, closing_day)

    due_date = _due_date_for_closing(closing_date, closing_day, due_day)
    return BillingCycle(closing_date=closing_date, due_date=due_date)


def next_cycle(cycle: BillingCycle, closing_day: int, due_day: int) -> BillingCycle:
    next_month = add_months(cycle.closing_date, 1)
    next_closing = with_day(next_month.year, next_month.month, closing_day)
    due_date = _due_date_for_closing(next_closing, closing_day, due_day)
    return BillingCycle(closing_date=next_closing, due_date=due_date)


def installment_cycles(
    purchase_date: date, closing_day: int, due_day: int, count: int
) -> list[BillingCycle]:
    cycle = cycle_for_date(purchase_date, closing_day, due_day)
    cycles = [cycle]
    for _ in range(count - 1):
        cycle = next_cycle(cycle, closing_day, due_day)
        cycles.append(cycle)
    return cycles


def period_start_for(closing_date: date, closing_day: int) -> date:
    previous_month = add_months(closing_date, -1)
    previous_closing = with_day(previous_month.year, previous_month.month, closing_day)
    return previous_closing + timedelta(days=1)


def effective_invoice_status(status: InvoiceStatus, closing_date: date, today: date) -> InvoiceStatus:
    """'closed' é derivado na leitura quando a data de fechamento já passou; 'paid' é persistido explicitamente.

    `>` e não `>=`: no PRÓPRIO dia do fechamento, `cycle_for_date` (linha
    ~29: `if reference.day > closing_day`) ainda considera compras feitas
    naquele dia como pertencentes a ESTE ciclo (closing_day não é maior que
    closing_day) — então a fatura precisa continuar `OPEN` durante todo o
    dia do fechamento, não virar `CLOSED` já pela manhã."""
    if status == InvoiceStatus.OPEN and today > closing_date:
        return InvoiceStatus.CLOSED
    return status
