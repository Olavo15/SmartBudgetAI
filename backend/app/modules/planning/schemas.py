import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.core.money import Money, Name
from app.modules.planning.domain import BudgetStatus


class BudgetSetRequest(BaseModel):
    category_id: uuid.UUID
    month: date
    budgeted_amount: Money


class CategoryBudgetResponse(BaseModel):
    budget_id: uuid.UUID
    category_id: uuid.UUID
    category_name: str
    budgeted_amount: Decimal
    spent: Decimal
    status: BudgetStatus


class MonthSummaryResponse(BaseModel):
    month: date
    budgeted_total: Decimal
    spent_total: Decimal
    available: Decimal
    percent_used: Decimal
    categories: list[CategoryBudgetResponse]
    # BL-06: despesas do mês SEM categoria (compra de cartão, obrigação ou
    # transação lançados sem escolher uma) — para a tela sempre fechar com
    # "Despesas do mês" do painel, em vez de parecer que falta dinheiro.
    uncategorized_spent: Decimal


class GoalCreateRequest(BaseModel):
    name: Name
    target_amount: Money
    target_date: date | None = None


class ContributionCreateRequest(BaseModel):
    amount: Money
    contributed_on: date


class GoalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    target_amount: Decimal
    current_amount: Decimal
    target_date: date | None
    projected_completion: date | None
