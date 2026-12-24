from datetime import date

from app.core.dates import add_months, days_in_month, with_day


def test_add_months_within_same_year():
    assert add_months(date(2026, 1, 15), 2) == date(2026, 3, 15)


def test_add_months_rolls_over_year():
    assert add_months(date(2026, 11, 29), 3) == date(2027, 2, 28)


def test_add_months_clamps_day_to_shorter_month():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)


def test_add_months_handles_leap_year_february():
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)


def test_with_day_clamps_to_month_length():
    assert with_day(2026, 2, 31) == date(2026, 2, 28)


def test_days_in_month_handles_december():
    assert days_in_month(2026, 12) == 31
