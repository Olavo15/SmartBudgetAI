import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.modules.behavior.domain import TrendDirection


class RecurringPatternResponse(BaseModel):
    description: str
    category_name: str | None
    occurrences: int
    average_amount: Decimal
    typical_day_of_month: int
    last_occurred_on: date


class CategoryHabitResponse(BaseModel):
    category_id: uuid.UUID
    category_name: str
    average_amount: Decimal
    current_month_amount: Decimal
    trend: TrendDirection
