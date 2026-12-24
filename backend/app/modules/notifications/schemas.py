import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.core.money import SignedMoney
from app.modules.notifications.domain import NotificationKind, SourceType


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: NotificationKind
    source_type: SourceType
    source_id: uuid.UUID
    title: str
    message: str
    due_date: date | None
    is_read: bool


class NotificationPreferenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    due_soon_horizon_days: int
    negative_balance_threshold: Decimal
    enabled: bool
    weekly_enabled: bool
    monthly_enabled: bool
    max_alerts_per_day: int
    quiet_hours_start: int | None
    quiet_hours_end: int | None


class NotificationPreferenceUpdateRequest(BaseModel):
    due_soon_horizon_days: int | None = None
    # A5: sem gt=0 — é um limiar assinado (ver negative_balance_alert), não
    # um valor monetário estritamente positivo; ainda assim precisa da
    # mesma precisão/limite de dígitos de Numeric(18, 2).
    negative_balance_threshold: SignedMoney | None = None
    enabled: bool | None = None
    weekly_enabled: bool | None = None
    monthly_enabled: bool | None = None
    max_alerts_per_day: int | None = None
    # A17: hora 99 era aceita e gravada sem validação nenhuma.
    quiet_hours_start: int | None = Field(default=None, ge=0, le=23)
    quiet_hours_end: int | None = Field(default=None, ge=0, le=23)
