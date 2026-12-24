import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum


class NotificationKind(str, Enum):
    DUE_SOON = "due_soon"
    OVERDUE = "overdue"
    NEGATIVE_BALANCE_RISK = "negative_balance_risk"
    BUDGET_OVER = "budget_over"
    # U7: o tutorial promete "aviso quando um orçamento está perto de
    # estourar", mas só existia alerta para orçamento JÁ estourado
    # (BUDGET_OVER) — nada disparava no território "perto".
    BUDGET_NEAR = "budget_near"
    SPENDING_TREND_UP = "spending_trend_up"
    MONTH_CLOSED = "month_closed"
    GOAL_OFF_TRACK = "goal_off_track"


class SourceType(str, Enum):
    OBLIGATION = "obligation"
    DEBT_INSTALLMENT = "debt_installment"
    INVOICE = "invoice"
    ACCOUNT = "account"
    CATEGORY = "category"
    GOAL = "goal"
    MONTH = "month"


@dataclass(frozen=True)
class DueItem:
    source_type: SourceType
    source_id: uuid.UUID
    name: str
    amount: Decimal
    due_date: date
    is_overdue: bool


@dataclass(frozen=True)
class AlertCandidate:
    kind: NotificationKind
    source_type: SourceType
    source_id: uuid.UUID
    title: str
    message: str
    due_date: date | None


def _format_brl(amount: Decimal) -> str:
    """A17: o texto do alerta usava o `Decimal` cru (`R$ 1000.00`, ponto
    decimal, sem separador de milhar) — fora do padrão brasileiro (ver U11,
    mesmo problema do lado do frontend em `format_brl` de `money.rs`)."""
    return f"R$ {amount:,.2f}".translate(str.maketrans(",.", ".,"))


def _format_date_br(value: date) -> str:
    return value.strftime("%d/%m/%Y")


def due_item_to_alert(item: DueItem) -> AlertCandidate:
    kind = NotificationKind.OVERDUE if item.is_overdue else NotificationKind.DUE_SOON
    verb = "venceu" if item.is_overdue else "vence"
    return AlertCandidate(
        kind=kind,
        source_type=item.source_type,
        source_id=item.source_id,
        title=item.name,
        message=f"{item.name} {verb} em {_format_date_br(item.due_date)} ({_format_brl(item.amount)}).",
        due_date=item.due_date,
    )


def period_scoped_id(*parts: str) -> uuid.UUID:
    """Gera um id determinístico para um (assunto, período) — usado como
    source_id para que um alerta recorrente (ex.: orçamento estourado todo
    mês) seja deduplicado por período em vez de nunca mais se repetir."""
    return uuid.uuid5(uuid.NAMESPACE_URL, ":".join(parts))


def negative_balance_alert(
    account_id: uuid.UUID, account_name: str, balance: Decimal, threshold: Decimal, today: date
) -> AlertCandidate | None:
    if balance >= threshold:
        return None
    # A17: antes usava `account_id` cru como `source_id` — a dedup
    # (user_id, kind, source_type, source_id) então só deixava esse alerta
    # disparar UMA VEZ NA VIDA por conta, mesmo que o saldo voltasse a ficar
    # positivo e negativasse de novo meses depois. Escopo semanal (ano+semana
    # ISO) deixa o alerta repetir a cada semana em que a condição persistir,
    # sem repetir várias vezes dentro da mesma semana.
    year, week, _ = today.isocalendar()
    return AlertCandidate(
        kind=NotificationKind.NEGATIVE_BALANCE_RISK,
        source_type=SourceType.ACCOUNT,
        source_id=period_scoped_id("negative-balance", str(account_id), f"{year}-W{week:02d}"),
        title=f"Saldo baixo em {account_name}",
        message=(
            f"{account_name} está com saldo de {_format_brl(balance)}, "
            f"abaixo do limite de {_format_brl(threshold)}."
        ),
        due_date=None,
    )


def budget_over_alert(
    category_id: uuid.UUID, category_name: str, month: date, spent: Decimal, budgeted: Decimal
) -> AlertCandidate:
    return AlertCandidate(
        kind=NotificationKind.BUDGET_OVER,
        source_type=SourceType.CATEGORY,
        source_id=period_scoped_id("budget-over", str(category_id), month.isoformat()),
        title=f"{category_name} passou do orçamento",
        message=(
            f"Gasto de {_format_brl(spent)} em {category_name}, "
            f"acima do orçado de {_format_brl(budgeted)} neste mês."
        ),
        due_date=None,
    )


def budget_near_alert(
    category_id: uuid.UUID, category_name: str, month: date, spent: Decimal, budgeted: Decimal
) -> AlertCandidate:
    """U7: mesmo gatilho de `BudgetStatus.WARNING` (>= 90% do orçado, ver
    `planning.domain.classify_budget`) — dispara ANTES de estourar, não
    depois."""
    return AlertCandidate(
        kind=NotificationKind.BUDGET_NEAR,
        source_type=SourceType.CATEGORY,
        source_id=period_scoped_id("budget-near", str(category_id), month.isoformat()),
        title=f"{category_name} está perto do orçamento",
        message=(
            f"Gasto de {_format_brl(spent)} em {category_name}, "
            f"perto do orçado de {_format_brl(budgeted)} neste mês."
        ),
        due_date=None,
    )


def spending_trend_alert(
    category_id: uuid.UUID, category_name: str, month: date, current_amount: Decimal, average_amount: Decimal
) -> AlertCandidate:
    return AlertCandidate(
        kind=NotificationKind.SPENDING_TREND_UP,
        source_type=SourceType.CATEGORY,
        source_id=period_scoped_id("trend-up", str(category_id), month.isoformat()),
        title=f"Gasto em {category_name} subindo",
        message=(
            f"{_format_brl(current_amount)} em {category_name} este mês, "
            f"acima da média de {_format_brl(average_amount)}."
        ),
        due_date=None,
    )


def month_closed_alert(month: date, income: Decimal, expense: Decimal, surplus: Decimal) -> AlertCandidate:
    tone = "superávit" if surplus >= 0 else "déficit"
    return AlertCandidate(
        kind=NotificationKind.MONTH_CLOSED,
        source_type=SourceType.MONTH,
        source_id=period_scoped_id("month-closed", month.isoformat()),
        title=f"Fechamento de {month.strftime('%m/%Y')}",
        message=(
            f"Receitas de {_format_brl(income)}, despesas de {_format_brl(expense)}, "
            f"{tone} de {_format_brl(abs(surplus))}."
        ),
        due_date=None,
    )


def goal_off_track_alert(
    goal_id: uuid.UUID, goal_name: str, month: date, target_date: date, projected_completion: date
) -> AlertCandidate | None:
    if projected_completion <= target_date:
        return None
    return AlertCandidate(
        kind=NotificationKind.GOAL_OFF_TRACK,
        source_type=SourceType.GOAL,
        source_id=period_scoped_id("goal-off-track", str(goal_id), month.isoformat()),
        title=f"Meta \"{goal_name}\" fora do previsto",
        message=(
            f"No ritmo atual de aportes, a previsão de conclusão é {projected_completion.strftime('%m/%Y')}, "
            f"depois do prazo de {target_date.strftime('%m/%Y')}."
        ),
        due_date=None,
    )


def in_quiet_hours(now_hour: int, start_hour: int | None, end_hour: int | None) -> bool:
    """Horário silencioso configurado pelo usuário. Suporta intervalos que
    cruzam a meia-noite (ex.: 22h às 7h)."""
    if start_hour is None or end_hour is None:
        return False
    if start_hour == end_hour:
        return False
    if start_hour < end_hour:
        return start_hour <= now_hour < end_hour
    return now_hour >= start_hour or now_hour < end_hour
