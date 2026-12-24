from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class ForecastAccuracyResponse(BaseModel):
    horizon_month: date
    predicted_income: Decimal | None
    actual_income: Decimal
    income_error_pct: Decimal | None
    predicted_expense: Decimal | None
    actual_expense: Decimal
    expense_error_pct: Decimal | None
    predicted_net_worth: Decimal | None
    actual_net_worth: Decimal
    net_worth_error_pct: Decimal | None


class CategorizationAccuracyResponse(BaseModel):
    evaluated_count: int
    matched_count: int
    accuracy_pct: Decimal | None


class FeedbackQualityResponse(BaseModel):
    subject_type: str
    helpful_count: int
    not_helpful_count: int
    helpful_ratio_pct: Decimal | None


class EvaluationSummaryResponse(BaseModel):
    forecast_accuracy: list[ForecastAccuracyResponse]
    categorization_accuracy: CategorizationAccuracyResponse
    feedback_quality: list[FeedbackQualityResponse]
