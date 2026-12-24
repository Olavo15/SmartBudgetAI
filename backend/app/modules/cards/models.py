import uuid
from datetime import date as date_
from decimal import Decimal

from sqlalchemy import Boolean, Date, Enum as SAEnum, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.modules.cards.domain import CardInstallmentStatus, InvoiceStatus


class CreditCard(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "credit_cards"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    liability_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    credit_limit: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    closing_day: Mapped[int] = mapped_column(Integer, nullable=False)
    due_day: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Invoice(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "invoices"
    __table_args__ = (UniqueConstraint("card_id", "closing_date", name="uq_invoice_card_closing_date"),)

    card_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("credit_cards.id"), nullable=False, index=True)
    period_start: Mapped[date_] = mapped_column(Date, nullable=False)
    closing_date: Mapped[date_] = mapped_column(Date, nullable=False)
    due_date: Mapped[date_] = mapped_column(Date, nullable=False)
    status: Mapped[InvoiceStatus] = mapped_column(
        SAEnum(InvoiceStatus, name="invoice_status"), nullable=False, default=InvoiceStatus.OPEN
    )

    installments: Mapped[list["CardInstallment"]] = relationship(back_populates="invoice")


class CardPurchase(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "card_purchases"

    card_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("credit_cards.id"), nullable=False, index=True)
    expense_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("journal_entries.id"), nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    purchase_date: Mapped[date_] = mapped_column(Date, nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    is_reversed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # BL-06: espelha journal_entries.category_id (ver LedgerService.
    # post_entry) — mesma duplicação que Transaction.category_id já tem,
    # para a tela de cartões mostrar/editar a categoria sem precisar
    # juntar com journal_entries.
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id"), nullable=True, index=True
    )

    installments: Mapped[list["CardInstallment"]] = relationship(
        back_populates="purchase", cascade="all, delete-orphan"
    )


class CardInstallment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "card_installments"

    purchase_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("card_purchases.id"), nullable=False, index=True
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id"), nullable=False, index=True)
    installment_number: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    due_date: Mapped[date_] = mapped_column(Date, nullable=False)
    status: Mapped[CardInstallmentStatus] = mapped_column(
        SAEnum(CardInstallmentStatus, name="card_installment_status"),
        nullable=False,
        default=CardInstallmentStatus.PENDING,
    )
    # BL-04: qual pagamento pagou esta parcela — sem o vínculo, estornar UM
    # pagamento de uma fatura reaberta (uma compra nova pode reabrir uma
    # fatura já paga, ver CardService._get_or_create_invoice) não tinha
    # como saber quais parcelas voltam a pendente e quais pertencem a um
    # pagamento mais recente ainda válido.
    paid_by_payment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("payments.id"), nullable=True, index=True
    )

    purchase: Mapped["CardPurchase"] = relationship(back_populates="installments")
    invoice: Mapped["Invoice"] = relationship(back_populates="installments")
