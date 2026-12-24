import uuid
from datetime import date as date_
from decimal import Decimal

from sqlalchemy import Date, Enum as SAEnum, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.modules.obligations.domain import ObligationStatus, RecurrenceFrequency


class RecurringRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "recurring_rules"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    frequency: Mapped[RecurrenceFrequency] = mapped_column(
        SAEnum(RecurrenceFrequency, name="recurrence_frequency"), nullable=False
    )
    start_date: Mapped[date_] = mapped_column(Date, nullable=False)
    end_date: Mapped[date_ | None] = mapped_column(Date, nullable=True)
    expense_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    liability_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    # BL-06: categoria herdada por toda ocorrência gerada por esta regra
    # (ver ObligationService.generate_occurrences).
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id"), nullable=True, index=True
    )


class Obligation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "obligations"
    __table_args__ = (
        UniqueConstraint("recurring_rule_id", "due_date", name="uq_obligation_rule_due_date"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    due_date: Mapped[date_] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[ObligationStatus] = mapped_column(
        SAEnum(ObligationStatus, name="obligation_status"),
        nullable=False,
        default=ObligationStatus.PENDING,
    )
    recurring_rule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("recurring_rules.id"), nullable=True
    )
    expense_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    liability_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("journal_entries.id"), nullable=False, index=True
    )
    # BL-06: espelha journal_entries.category_id — mesma duplicação de
    # Transaction.category_id, para a tela mostrar/filtrar sem juntar com
    # journal_entries.
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id"), nullable=True, index=True
    )
