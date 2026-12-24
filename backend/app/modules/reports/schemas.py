import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class NetWorthByType(BaseModel):
    asset: Decimal
    liability: Decimal
    net_worth: Decimal


class UpcomingItem(BaseModel):
    kind: str
    id: uuid.UUID
    name: str
    amount: Decimal
    due_date: date
    is_overdue: bool


class OpenInvoicesSummary(BaseModel):
    total: Decimal
    card_count: int
    next_due_date: date | None


class CashflowWeek(BaseModel):
    week_label: str
    start_date: date
    amount: Decimal


class DashboardResponse(BaseModel):
    net_worth: NetWorthByType
    month_income: Decimal
    month_expense: Decimal
    open_invoices: OpenInvoicesSummary
    cashflow_weeks: list[CashflowWeek]
    upcoming: list[UpcomingItem]
    overdue_count: int


class NetWorthHistoryPoint(BaseModel):
    month: date
    asset: Decimal
    liability: Decimal
    net_worth: Decimal


class MonthlyTotals(BaseModel):
    month: date
    income: Decimal
    expense: Decimal
    surplus: Decimal


class CategorySpend(BaseModel):
    category: str
    amount: Decimal


class Highlight(BaseModel):
    title: str
    detail: str
    tone: str


class ReportsOverviewResponse(BaseModel):
    months: list[MonthlyTotals]
    category_breakdown: list[CategorySpend]
    highlights: list[Highlight]
