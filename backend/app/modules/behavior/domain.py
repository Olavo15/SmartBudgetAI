import statistics
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum

MIN_OCCURRENCES = 3
MIN_DISTINCT_MONTHS = 3
TREND_THRESHOLD_PCT = Decimal("10")


class TrendDirection(str, Enum):
    UP = "up"
    DOWN = "down"
    STABLE = "stable"


@dataclass(frozen=True)
class TransactionPoint:
    description: str
    category_name: str | None
    amount: Decimal
    occurred_on: date


@dataclass(frozen=True)
class RecurringPattern:
    description: str
    category_name: str | None
    occurrences: int
    average_amount: Decimal
    typical_day_of_month: int
    last_occurred_on: date


def normalize_description(text: str) -> str:
    return " ".join(text.strip().lower().split())


def median_day_of_month(points: list[TransactionPoint]) -> int:
    days = sorted(p.occurred_on.day for p in points)
    return int(statistics.median(days))


def detect_recurring_patterns(points: list[TransactionPoint]) -> list[RecurringPattern]:
    """Agrupa despesas por descrição normalizada e sinaliza como recorrência
    candidata somente quando houver ocorrências suficientes espalhadas por
    meses distintos — nenhuma inferência de IA, só contagem e média."""
    groups: dict[str, list[TransactionPoint]] = {}
    for point in points:
        key = normalize_description(point.description)
        groups.setdefault(key, []).append(point)

    patterns: list[RecurringPattern] = []
    for key, group in groups.items():
        distinct_months = {(p.occurred_on.year, p.occurred_on.month) for p in group}
        if len(group) < MIN_OCCURRENCES or len(distinct_months) < MIN_DISTINCT_MONTHS:
            continue

        latest = max(group, key=lambda p: p.occurred_on)
        average_amount = sum((p.amount for p in group), Decimal("0")) / len(group)
        patterns.append(
            RecurringPattern(
                description=latest.description,
                category_name=latest.category_name,
                occurrences=len(group),
                average_amount=average_amount,
                typical_day_of_month=median_day_of_month(group),
                last_occurred_on=latest.occurred_on,
            )
        )

    patterns.sort(key=lambda p: p.occurrences, reverse=True)
    return patterns


@dataclass(frozen=True)
class CategoryHabit:
    category_id: uuid.UUID
    category_name: str
    average_amount: Decimal
    current_month_amount: Decimal
    trend: TrendDirection


def classify_trend(current_month_amount: Decimal, previous_months_amounts: list[Decimal]) -> TrendDirection:
    previous = [a for a in previous_months_amounts if a > 0]
    if not previous:
        return TrendDirection.STABLE
    average = sum(previous, Decimal("0")) / len(previous)
    if average <= 0:
        return TrendDirection.STABLE

    diff_pct = ((current_month_amount - average) / average) * 100
    if diff_pct >= TREND_THRESHOLD_PCT:
        return TrendDirection.UP
    if diff_pct <= -TREND_THRESHOLD_PCT:
        return TrendDirection.DOWN
    return TrendDirection.STABLE
