import uuid
from datetime import date as date_
from decimal import Decimal

from sqlalchemy import Boolean, Date, ForeignKey, Integer, Numeric, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ForecastSnapshot(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Registro imutável do que foi previsto para um mês, capturado assim que
    a previsão é feita — a base de comparação (baseline) para medir o erro
    real depois que o mês fecha. Uma linha por usuário por mês de horizonte."""

    __tablename__ = "forecast_snapshots"
    __table_args__ = (UniqueConstraint("user_id", "horizon_month", name="uq_forecast_snapshot_user_month"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    horizon_month: Mapped[date_] = mapped_column(Date, nullable=False)
    basis_months: Mapped[int] = mapped_column(Integer, nullable=False)
    predicted_income: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    predicted_expense: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    predicted_net_worth: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)


class CategorizationFeedback(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Avaliação 'sombra': toda vez que uma transação é categorizada, registra
    se a sugestão do classificador (calculada ANTES de aprender com essa
    transação) teria batido com a escolha real do usuário. Não guarda a
    descrição nem as categorias em si — só o resultado, por minimização de
    dados."""

    __tablename__ = "categorization_feedback"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    had_suggestion: Mapped[bool] = mapped_column(Boolean, nullable=False)
    matched: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
