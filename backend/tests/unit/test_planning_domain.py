from datetime import date
from decimal import Decimal

from app.modules.planning.domain import (
    BudgetStatus,
    Contribution,
    classify_budget,
    first_day_of_month,
    next_month,
    project_completion_date,
)


def test_classify_budget_under_90_percent_is_ok():
    assert classify_budget(Decimal("420.00"), Decimal("600.00")) == BudgetStatus.OK


def test_classify_budget_between_90_and_100_percent_is_warning():
    assert classify_budget(Decimal("1800.00"), Decimal("1900.00")) == BudgetStatus.WARNING


def test_classify_budget_over_100_percent_is_over():
    assert classify_budget(Decimal("510.00"), Decimal("400.00")) == BudgetStatus.OVER


def test_classify_budget_zero_budget_with_spending_is_over():
    assert classify_budget(Decimal("10.00"), Decimal("0.00")) == BudgetStatus.OVER


def test_first_day_of_month():
    assert first_day_of_month(date(2026, 11, 29)) == date(2026, 11, 1)


def test_next_month_rolls_over_year():
    assert next_month(date(2026, 12, 1)) == date(2027, 1, 1)


def test_project_completion_returns_today_when_already_met():
    result = project_completion_date(Decimal("100.00"), Decimal("100.00"), [], date(2026, 11, 29))
    assert result == date(2026, 11, 29)


def test_project_completion_returns_none_without_contributions():
    result = project_completion_date(Decimal("0.00"), Decimal("1000.00"), [], date(2026, 11, 29))
    assert result is None


def test_project_completion_extrapolates_from_contribution_rate():
    contributions = [
        Contribution(Decimal("300.00"), date(2026, 9, 1)),
        Contribution(Decimal("300.00"), date(2026, 10, 1)),
        Contribution(Decimal("300.00"), date(2026, 11, 1)),
    ]
    # ritmo: 900/3 meses = 300/mes; faltam 900 -> 3 meses
    result = project_completion_date(Decimal("900.00"), Decimal("1800.00"), contributions, date(2026, 11, 29))
    assert result == date(2027, 2, 1)
