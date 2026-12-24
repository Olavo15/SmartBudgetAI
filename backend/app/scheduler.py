import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rls_context import set_rls_user
from app.database.session import async_session_factory, engine
from app.modules.evaluation.service import EvaluationService
from app.modules.identity.repository import MfaChallengeRepository, PasswordResetRepository, SessionRepository, UserRepository
from app.modules.knowledge.service import KnowledgeService
from app.modules.notifications.service import NotificationService
from app.modules.obligations.service import ObligationService

logger = logging.getLogger(__name__)

# D10: margem de retenção antes de apagar um registro de autenticação já
# vencido/consumido — curta o bastante para não deixar as tabelas crescerem
# para sempre, mas evita apagar algo da mesma janela em que ainda poderia
# interessar a uma investigação de incidente de segurança em curso.
_AUTH_RECORDS_RETENTION = timedelta(days=7)

# B11: horizonte de geração das "Contas a pagar (mensal)" — rodando todo dia,
# 35 dias (um pouco mais que um mês) garante que a próxima ocorrência de
# qualquer regra mensal já exista com folga quando o usuário abrir a tela,
# sem gerar uma lista enorme de obrigações futuras de uma vez.
_RECURRING_OBLIGATION_HORIZON_DAYS = 35

UserJobHandler = Callable[[AsyncSession, uuid.UUID], Awaitable[None]]


@asynccontextmanager
async def _job_lock(job_id: str):
    """Lock consultivo de TRANSAÇÃO (`pg_try_advisory_xact_lock`), não de
    sessão: se a aplicação escalar para múltiplas réplicas, só uma delas
    executa cada disparo do cron — as demais detectam o lock ocupado e pulam
    a execução em vez de duplicar efeitos colaterais (notificações,
    snapshots, refresh de indicadores).

    Deliberadamente NÃO usa `pg_try_advisory_lock` (lock de sessão) com
    `pg_advisory_unlock` manual no `finally`: se o `unlock` falhasse por
    qualquer motivo transitório enquanto a conexão física sobrevive e volta
    pro pool, o lock ficaria preso para sempre e o job correspondente pararia
    de rodar silenciosamente em todas as execuções futuras. O lock de
    transação é liberado automaticamente pelo Postgres no commit/rollback —
    não depende de uma segunda chamada SQL ter sucesso."""
    async with engine.connect() as conn:
        async with conn.begin():
            acquired = bool(
                (
                    await conn.execute(
                        text("SELECT pg_try_advisory_xact_lock(hashtext(:job_id)::bigint)"), {"job_id": job_id}
                    )
                ).scalar_one()
            )
            yield acquired


async def _run_for_each_active_user(label: str, handler: UserJobHandler) -> None:
    async with async_session_factory() as session:
        user_ids = await UserRepository(session).list_active_ids()

    for user_id in user_ids:
        async with async_session_factory() as session:
            try:
                # Mesmo contexto de RLS de uma requisição autenticada — sem
                # isto, nenhuma linha do usuário seria visível (negação por
                # padrão) e os jobs rodariam silenciosamente sem fazer nada.
                await set_rls_user(session, user_id)
                await handler(session, user_id)
                await session.commit()
            except Exception:
                await session.rollback()
                logger.exception("Falha ao rodar job proativo '%s' para o usuário %s", label, user_id)


async def run_daily_job() -> None:
    async def handle(session: AsyncSession, user_id: uuid.UUID) -> None:
        await NotificationService(session).generate_alerts(user_id)
        up_to = date.today() + timedelta(days=_RECURRING_OBLIGATION_HORIZON_DAYS)
        await ObligationService(session).generate_due_occurrences_for_user(user_id, up_to)

    async with _job_lock("proactive-daily") as acquired:
        if not acquired:
            logger.warning("Job 'daily' já está rodando em outra réplica; pulando esta execução.")
            return
        await _run_for_each_active_user("daily", handle)


async def run_weekly_job() -> None:
    async def handle(session: AsyncSession, user_id: uuid.UUID) -> None:
        await NotificationService(session).generate_weekly_alerts(user_id)

    async with _job_lock("proactive-weekly") as acquired:
        if not acquired:
            logger.warning("Job 'weekly' já está rodando em outra réplica; pulando esta execução.")
            return
        await _run_for_each_active_user("weekly", handle)


async def run_monthly_job() -> None:
    async def handle(session: AsyncSession, user_id: uuid.UUID) -> None:
        await NotificationService(session).generate_monthly_alerts(user_id)
        # Mesmo ponto de corte do mês: é quando a previsão do "próximo mês"
        # passa a valer, então é o momento certo de congelar o baseline que
        # será comparado contra o real depois que esse mês fechar.
        await EvaluationService(session).snapshot_forecast_if_needed(user_id)

    async with _job_lock("proactive-monthly") as acquired:
        if not acquired:
            logger.warning("Job 'monthly' já está rodando em outra réplica; pulando esta execução.")
            return
        await _run_for_each_active_user("monthly", handle)


async def run_knowledge_refresh_job() -> None:
    async with _job_lock("knowledge-refresh") as acquired:
        if not acquired:
            logger.warning("Job 'knowledge-refresh' já está rodando em outra réplica; pulando esta execução.")
            return
        async with async_session_factory() as session:
            try:
                await KnowledgeService(session).refresh_indicators()
                await session.commit()
            except Exception:
                await session.rollback()
                logger.exception("Falha ao atualizar indicadores econômicos do Banco Central.")


async def run_auth_cleanup_job() -> None:
    """D10: sessões, desafios de MFA e tokens de reset vencidos/consumidos
    só deixavam de ser ACEITOS — nunca eram removidos do banco. Roda uma
    única vez (não por usuário): estas tabelas não têm RLS de propósito
    (são consultadas pelo hash do token antes de sabermos quem é o usuário
    atual — ver os docstrings dos modelos em identity/models.py)."""
    async with _job_lock("auth-records-cleanup") as acquired:
        if not acquired:
            logger.warning("Job 'auth-records-cleanup' já está rodando em outra réplica; pulando esta execução.")
            return
        before = datetime.now(timezone.utc) - _AUTH_RECORDS_RETENTION
        async with async_session_factory() as session:
            try:
                sessions_deleted = await SessionRepository(session).delete_expired(before)
                challenges_deleted = await MfaChallengeRepository(session).delete_expired(before)
                reset_tokens_deleted = await PasswordResetRepository(session).delete_expired(before)
                await session.commit()
                logger.info(
                    "Limpeza de registros de autenticação: %d sessões, %d desafios de MFA, %d tokens de reset.",
                    sessions_deleted,
                    challenges_deleted,
                    reset_tokens_deleted,
                )
            except Exception:
                await session.rollback()
                logger.exception("Falha ao limpar registros de autenticação vencidos.")


def create_scheduler() -> AsyncIOScheduler:
    """Agendador em processo (sem infraestrutura externa) para os tiers
    diário/semanal/mensal do Proactive Engine e a coleta agendada de
    indicadores econômicos reais do Knowledge Engine."""
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        run_daily_job, CronTrigger(hour=6, minute=0, timezone="UTC"), id="proactive-daily", replace_existing=True
    )
    scheduler.add_job(
        run_weekly_job,
        CronTrigger(day_of_week="mon", hour=7, minute=0, timezone="UTC"),
        id="proactive-weekly",
        replace_existing=True,
    )
    scheduler.add_job(
        run_monthly_job,
        CronTrigger(day=1, hour=8, minute=0, timezone="UTC"),
        id="proactive-monthly",
        replace_existing=True,
    )
    scheduler.add_job(
        run_knowledge_refresh_job,
        CronTrigger(hour=5, minute=0, timezone="UTC"),
        id="knowledge-refresh",
        replace_existing=True,
    )
    scheduler.add_job(
        run_auth_cleanup_job,
        CronTrigger(hour=4, minute=0, timezone="UTC"),
        id="auth-records-cleanup",
        replace_existing=True,
    )
    return scheduler
