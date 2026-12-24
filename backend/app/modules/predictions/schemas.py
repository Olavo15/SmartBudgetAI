from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class ForecastPointResponse(BaseModel):
    expected: Decimal
    lower: Decimal
    upper: Decimal


class MonthForecastResponse(BaseModel):
    horizon_month: date
    basis_months: int
    income: ForecastPointResponse | None
    expense: ForecastPointResponse | None
    projected_net_worth: ForecastPointResponse | None
    insufficient_history: bool
