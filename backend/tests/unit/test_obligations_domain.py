from datetime import date

from app.modules.obligations.domain import ObligationStatus, RecurrenceFrequency, effective_status, generate_due_dates


def test_generate_due_dates_monthly_without_end_date():
    due_dates = generate_due_dates(
        start_date=date(2026, 1, 31),
        frequency=RecurrenceFrequency.MONTHLY,
        up_to=date(2026, 4, 30),
        end_date=None,
    )
    assert due_dates == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)]


def test_generate_due_dates_respects_end_date():
    due_dates = generate_due_dates(
        start_date=date(2026, 1, 1),
        frequency=RecurrenceFrequency.MONTHLY,
        up_to=date(2026, 12, 31),
        end_date=date(2026, 3, 1),
    )
    assert due_dates == [date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1)]


def test_pending_obligation_past_due_date_is_overdue():
    status = effective_status(ObligationStatus.PENDING, date(2026, 1, 1), today=date(2026, 1, 2))
    assert status == ObligationStatus.OVERDUE


def test_pending_obligation_not_yet_due_stays_pending():
    status = effective_status(ObligationStatus.PENDING, date(2026, 1, 10), today=date(2026, 1, 2))
    assert status == ObligationStatus.PENDING


def test_paid_obligation_status_is_not_overridden_even_if_past_due():
    status = effective_status(ObligationStatus.PAID, date(2026, 1, 1), today=date(2026, 2, 1))
    assert status == ObligationStatus.PAID
