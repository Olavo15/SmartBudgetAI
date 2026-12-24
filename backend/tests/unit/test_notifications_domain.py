import uuid
from datetime import date
from decimal import Decimal

from app.modules.notifications.domain import (
    DueItem,
    NotificationKind,
    SourceType,
    budget_over_alert,
    due_item_to_alert,
    goal_off_track_alert,
    in_quiet_hours,
    month_closed_alert,
    negative_balance_alert,
    period_scoped_id,
    spending_trend_alert,
)


def test_due_item_in_the_future_becomes_due_soon_alert():
    item = DueItem(
        source_type=SourceType.OBLIGATION,
        source_id=uuid.uuid4(),
        name="Aluguel",
        amount=Decimal("1200.00"),
        due_date=date(2026, 12, 10),
        is_overdue=False,
    )
    alert = due_item_to_alert(item)
    assert alert.kind == NotificationKind.DUE_SOON
    assert "vence" in alert.message


def test_overdue_due_item_becomes_overdue_alert():
    item = DueItem(
        source_type=SourceType.DEBT_INSTALLMENT,
        source_id=uuid.uuid4(),
        name="Empréstimo (1)",
        amount=Decimal("300.00"),
        due_date=date(2026, 11, 1),
        is_overdue=True,
    )
    alert = due_item_to_alert(item)
    assert alert.kind == NotificationKind.OVERDUE
    assert "venceu" in alert.message


def test_balance_above_threshold_produces_no_alert():
    assert (
        negative_balance_alert(uuid.uuid4(), "Carteira", Decimal("100.00"), Decimal("0.00"), date(2026, 12, 23))
        is None
    )


def test_balance_below_threshold_produces_alert():
    account_id = uuid.uuid4()
    alert = negative_balance_alert(
        account_id, "Carteira", Decimal("-50.00"), Decimal("0.00"), date(2026, 12, 23)
    )
    assert alert is not None
    assert alert.kind == NotificationKind.NEGATIVE_BALANCE_RISK
    # A17: `source_id` agora é escopado por semana (ver period_scoped_id),
    # não mais o `account_id` cru — senão o alerta só dispararia uma vez
    # na vida por conta.
    assert alert.source_id == period_scoped_id("negative-balance", str(account_id), "2026-W52")
    assert alert.due_date is None


def test_negative_balance_alert_is_scoped_to_the_iso_week_for_dedup():
    """Regressão A17: sem escopo por período, a dedup (user_id, kind,
    source_type, source_id) deixava esse alerta disparar uma única vez NA
    VIDA por conta — mesmo que o saldo voltasse a ficar positivo e
    negativasse de novo meses depois."""
    account_id = uuid.uuid4()
    same_week = negative_balance_alert(
        account_id, "Carteira", Decimal("-50.00"), Decimal("0.00"), date(2026, 12, 22)
    )
    other_week = negative_balance_alert(
        account_id, "Carteira", Decimal("-50.00"), Decimal("0.00"), date(2026, 12, 29)
    )
    assert same_week.source_id != other_week.source_id


def test_balance_equal_to_threshold_produces_no_alert():
    assert (
        negative_balance_alert(uuid.uuid4(), "Carteira", Decimal("0.00"), Decimal("0.00"), date(2026, 12, 23))
        is None
    )


def test_period_scoped_id_is_deterministic_and_distinct_per_period():
    category_id = str(uuid.uuid4())
    first = period_scoped_id("budget-over", category_id, "2026-11-01")
    same_again = period_scoped_id("budget-over", category_id, "2026-11-01")
    other_month = period_scoped_id("budget-over", category_id, "2026-12-01")

    assert first == same_again
    assert first != other_month


def test_budget_over_alert_fields():
    category_id = uuid.uuid4()
    alert = budget_over_alert(category_id, "Lazer", date(2026, 11, 1), Decimal("449.40"), Decimal("200.00"))
    assert alert.kind == NotificationKind.BUDGET_OVER
    assert alert.source_type == SourceType.CATEGORY
    assert "Lazer" in alert.title


def test_spending_trend_alert_fields():
    category_id = uuid.uuid4()
    alert = spending_trend_alert(category_id, "Lazer", date(2026, 11, 1), Decimal("449.40"), Decimal("15.96"))
    assert alert.kind == NotificationKind.SPENDING_TREND_UP
    assert alert.source_type == SourceType.CATEGORY


def test_month_closed_alert_reports_surplus():
    alert = month_closed_alert(date(2026, 11, 1), Decimal("6500.00"), Decimal("820.40"), Decimal("5679.60"))
    assert alert.kind == NotificationKind.MONTH_CLOSED
    assert "superávit" in alert.message


def test_month_closed_alert_reports_deficit():
    alert = month_closed_alert(date(2026, 11, 1), Decimal("1000.00"), Decimal("1500.00"), Decimal("-500.00"))
    assert "déficit" in alert.message


def test_goal_off_track_alert_none_when_on_time():
    goal_id = uuid.uuid4()
    alert = goal_off_track_alert(goal_id, "Viagem", date(2026, 11, 1), date(2027, 1, 1), date(2026, 12, 1))
    assert alert is None


def test_goal_off_track_alert_present_when_late():
    goal_id = uuid.uuid4()
    alert = goal_off_track_alert(goal_id, "Viagem", date(2026, 11, 1), date(2027, 1, 1), date(2027, 6, 1))
    assert alert is not None
    assert alert.kind == NotificationKind.GOAL_OFF_TRACK
    assert alert.source_type == SourceType.GOAL


def test_in_quiet_hours_without_configuration_is_always_false():
    assert in_quiet_hours(3, None, None) is False


def test_in_quiet_hours_same_day_window():
    assert in_quiet_hours(23, 22, 7) is True
    assert in_quiet_hours(3, 22, 7) is True
    assert in_quiet_hours(10, 22, 7) is False


def test_in_quiet_hours_normal_window():
    assert in_quiet_hours(9, 8, 18) is True
    assert in_quiet_hours(20, 8, 18) is False
