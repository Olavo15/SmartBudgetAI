from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum

from app.core.dates import add_months


class BudgetStatus(str, Enum):
    OK = "ok"
    WARNING = "warning"
    OVER = "over"


def classify_budget(spent: Decimal, budgeted: Decimal) -> BudgetStatus:
    if budgeted <= 0:
        return BudgetStatus.OVER if spent > 0 else BudgetStatus.OK
    ratio = spent / budgeted
    if ratio > 1:
        return BudgetStatus.OVER
    if ratio >= Decimal("0.9"):
        return BudgetStatus.WARNING
    return BudgetStatus.OK


def first_day_of_month(reference: date) -> date:
    return reference.replace(day=1)


def next_month(reference: date) -> date:
    if reference.month == 12:
        return reference.replace(year=reference.year + 1, month=1, day=1)
    return reference.replace(month=reference.month + 1, day=1)


@dataclass(frozen=True)
class Contribution:
    amount: Decimal
    contributed_on: date


def project_completion_date(
    current_amount: Decimal,
    target_amount: Decimal,
    contributions: list[Contribution],
    today: date,
) -> date | None:
    """Projeção linear simples: estima a data de conclusão da meta a partir do
    ritmo médio de aportes já feitos. Não é uma previsão de IA — é apenas
    (valor restante) / (ritmo médio mensal)."""
    remaining = target_amount - current_amount
    if remaining <= 0:
        return today
    if not contributions:
        return None

    first_contribution_date = min(c.contributed_on for c in contributions)
    months_elapsed = max(
        1,
        (today.year - first_contribution_date.year) * 12 + (today.month - first_contribution_date.month) + 1,
    )
    total_contributed = sum((c.amount for c in contributions), Decimal("0"))
    monthly_rate = total_contributed / months_elapsed
    if monthly_rate <= 0:
        return None

    months_needed = remaining / monthly_rate
    whole_months = int(months_needed) + (1 if months_needed % 1 > 0 else 0)
    whole_months = max(1, whole_months)
    return first_day_of_month(add_months(today, whole_months))
