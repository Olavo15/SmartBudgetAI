import uuid
from datetime import date as date_
from decimal import Decimal

from sqlalchemy import Boolean, Date, Enum as SAEnum, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.modules.notifications.domain import NotificationKind, SourceType


class NotificationPreference(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "notification_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    due_soon_horizon_days: Mapped[int] = mapped_column(default=7, nullable=False)
    negative_balance_threshold: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), default=Decimal("0"), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    weekly_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    monthly_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    max_alerts_per_day: Mapped[int] = mapped_column(default=20, nullable=False)
    quiet_hours_start: Mapped[int | None] = mapped_column(nullable=True)
    quiet_hours_end: Mapped[int | None] = mapped_column(nullable=True)


class Notification(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", "source_type", "source_id", name="uq_notification_dedup"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    kind: Mapped[NotificationKind] = mapped_column(
        SAEnum(NotificationKind, name="notification_kind"), nullable=False
    )
    source_type: Mapped[SourceType] = mapped_column(
        SAEnum(SourceType, name="notification_source_type"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    due_date: Mapped[date_ | None] = mapped_column(Date, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
