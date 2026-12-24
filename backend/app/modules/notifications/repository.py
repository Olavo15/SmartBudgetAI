import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.domain import NotificationKind, SourceType
from app.modules.notifications.models import Notification, NotificationPreference


class NotificationPreferenceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, preference: NotificationPreference) -> None:
        self._session.add(preference)

    async def get_by_user(self, user_id: uuid.UUID) -> NotificationPreference | None:
        result = await self._session.execute(
            select(NotificationPreference).where(NotificationPreference.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def get_or_create(self, user_id: uuid.UUID) -> NotificationPreference:
        """Upsert atômico: evita a corrida em que duas requisições concorrentes
        (ex.: GET /notifications e GET /notifications/preferences disparadas
        juntas pela tela de Alertas) veem 'nenhuma preferência' ao mesmo tempo
        e as duas tentam inserir, violando a unique constraint em user_id."""
        stmt = pg_insert(NotificationPreference).values(user_id=user_id).on_conflict_do_nothing(
            index_elements=["user_id"]
        )
        await self._session.execute(stmt)
        result = await self._session.execute(
            select(NotificationPreference).where(NotificationPreference.user_id == user_id)
        )
        return result.scalar_one()


class NotificationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def try_add(self, notification: Notification) -> bool:
        """A17: insere com `ON CONFLICT DO NOTHING` na mesma chave de dedup
        (`uq_notification_dedup`) — sem isso, duas chamadas concorrentes de
        `generate_alerts` (ex.: duas abas abrindo /notifications ao mesmo
        tempo, com um alerta novo por gerar) liam "ainda não existe" as duas
        antes de qualquer uma confirmar; a segunda `INSERT` quebrava com
        `IntegrityError` (500) em vez de simplesmente não duplicar. Devolve
        se a linha foi realmente inserida (para a chamadora decrementar o
        limite diário só quando um alerta de verdade for criado)."""
        stmt = (
            pg_insert(Notification)
            .values(
                user_id=notification.user_id,
                kind=notification.kind,
                source_type=notification.source_type,
                source_id=notification.source_id,
                title=notification.title,
                message=notification.message,
                due_date=notification.due_date,
            )
            .on_conflict_do_nothing(constraint="uq_notification_dedup")
            .returning(Notification.id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def get_existing_keys(
        self, user_id: uuid.UUID
    ) -> set[tuple[NotificationKind, SourceType, uuid.UUID]]:
        result = await self._session.execute(
            select(Notification.kind, Notification.source_type, Notification.source_id).where(
                Notification.user_id == user_id
            )
        )
        return {(row.kind, row.source_type, row.source_id) for row in result.all()}

    async def list_for_user(self, user_id: uuid.UUID) -> list[Notification]:
        result = await self._session.execute(
            select(Notification)
            .where(Notification.user_id == user_id)
            .order_by(Notification.is_read, Notification.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_id(self, notification_id: uuid.UUID) -> Notification | None:
        result = await self._session.execute(select(Notification).where(Notification.id == notification_id))
        return result.scalar_one_or_none()

    async def count_created_since(self, user_id: uuid.UUID, since: datetime) -> int:
        result = await self._session.execute(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == user_id, Notification.created_at >= since)
        )
        return result.scalar_one()
