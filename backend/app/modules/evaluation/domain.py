from dataclasses import dataclass
from datetime import date
from decimal import Decimal


def absolute_percentage_error(predicted: Decimal, actual: Decimal) -> Decimal | None:
    """Erro percentual absoluto. Indefinido (None) quando o valor real é zero
    — dividir por zero geraria um número sem significado, não um erro real."""
    if actual == 0:
        return None
    return (abs(predicted - actual) / abs(actual) * 100).quantize(Decimal("0.01"))


@dataclass(frozen=True)
class ForecastAccuracy:
    horizon_month: date
    predicted_income: Decimal | None
    actual_income: Decimal
    income_error_pct: Decimal | None
    predicted_expense: Decimal | None
    actual_expense: Decimal
    expense_error_pct: Decimal | None
    predicted_net_worth: Decimal | None
    actual_net_worth: Decimal
    net_worth_error_pct: Decimal | None


@dataclass(frozen=True)
class CategorizationAccuracy:
    evaluated_count: int
    matched_count: int
    accuracy_pct: Decimal | None


@dataclass(frozen=True)
class FeedbackQuality:
    subject_type: str
    helpful_count: int
    not_helpful_count: int
    helpful_ratio_pct: Decimal | None
