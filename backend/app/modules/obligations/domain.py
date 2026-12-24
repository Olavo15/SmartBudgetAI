from datetime import date
from enum import Enum

from app.core.dates import add_months


class ObligationStatus(str, Enum):
    PENDING = "pending"
    PAID = "paid"
    OVERDUE = "overdue"
    CANCELED = "canceled"


class RecurrenceFrequency(str, Enum):
    MONTHLY = "monthly"


def effective_status(status: ObligationStatus, due_date: date, today: date) -> ObligationStatus:
    """'overdue' é derivado na leitura a partir de 'pending' vencido; nunca é um status persistido diretamente."""
    if status == ObligationStatus.PENDING and due_date < today:
        return ObligationStatus.OVERDUE
    return status


def generate_due_dates(
    start_date: date, frequency: RecurrenceFrequency, up_to: date, end_date: date | None
) -> list[date]:
    if frequency != RecurrenceFrequency.MONTHLY:
        raise ValueError("Frequência não suportada.")

    limit = up_to if end_date is None else min(up_to, end_date)
    due_dates: list[date] = []
    months = 0
    while True:
        candidate = add_months(start_date, months)
        if candidate > limit:
            break
        due_dates.append(candidate)
        months += 1
    return due_dates
