from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class EconomicIndicatorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    series_code: str
    series_name: str
    reference_date: date
    value: Decimal
    unit: str
    source: str


class KnowledgeSearchResultResponse(BaseModel):
    content: str
    document_title: str
    source: str
    url: str | None
    published_at: date | None
    rank: float
