import uuid
from datetime import date as date_
from decimal import Decimal

from sqlalchemy import Date, Enum as SAEnum, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.modules.debts.domain import DebtStatus, InstallmentStatus


class Debt(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "debts"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    liability_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    principal_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    interest_rate: Mapped[Decimal | None] = mapped_column(Numeric(9, 4), nullable=True)
    interest_expense_account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id"), nullable=True
    )
    status: Mapped[DebtStatus] = mapped_column(
        SAEnum(DebtStatus, name="debt_status"), nullable=False, default=DebtStatus.ACTIVE
    )
    # BL-04: lançamento da contratação (ver DebtService.create_debt) — sem
    # guardar o vínculo, cancelar uma dívida não tinha como estornar o
    # principal reconhecido na criação. Aceita NULL só para dívidas
    # criadas antes desta coluna existir; essas não podem ser canceladas
    # (ver DebtService.cancel).
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("journal_entries.id"), nullable=True, index=True
    )

    installments: Mapped[list["DebtInstallment"]] = relationship(
        back_populates="debt", cascade="all, delete-orphan"
    )


class DebtInstallment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "debt_installments"

    debt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("debts.id"), nullable=False, index=True)
    installment_number: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date_] = mapped_column(Date, nullable=False, index=True)
    principal_component: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    interest_component: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("0"))
    status: Mapped[InstallmentStatus] = mapped_column(
        SAEnum(InstallmentStatus, name="debt_installment_status"),
        nullable=False,
        default=InstallmentStatus.PENDING,
    )

    debt: Mapped["Debt"] = relationship(back_populates="installments")
