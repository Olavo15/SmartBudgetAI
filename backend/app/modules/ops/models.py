from datetime import datetime

from sqlalchemy import DateTime, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SchedulerRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """D6: registro de execução de cada job do agendador (ver
    app/scheduler.py) — sem isto, um job que silenciosamente deixa de
    rodar (ex.: o processo estava fora do ar no horário disparado) só
    seria percebido pela AUSÊNCIA de um efeito (ex.: nenhuma obrigação
    recorrente gerada no mês), não por um sinal direto.

    Não tem `user_id`/RLS: é um dado operacional do sistema, não de um
    usuário (mesma categoria de economic_indicator_points)."""

    __tablename__ = "scheduler_runs"
    __table_args__ = (Index("ix_scheduler_runs_job_id_started_at", "job_id", "started_at"),)

    job_id: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # "running" | "success" | "failure" — sem enum de banco de propósito:
    # é só um rótulo operacional para a tela de administração, não uma
    # regra de domínio que precise de validação no nível do banco.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    error_message: Mapped[str | None] = mapped_column(String(2000), nullable=True)
