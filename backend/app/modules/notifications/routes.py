import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User
from app.modules.notifications.schemas import (
    NotificationPreferenceResponse,
    NotificationPreferenceUpdateRequest,
    NotificationResponse,
)
from app.modules.notifications.service import NotificationService

router = APIRouter(tags=["notifications"])


def get_notification_service(session: AsyncSession = Depends(get_db_session)) -> NotificationService:
    return NotificationService(session)


@router.get("/notifications", response_model=list[NotificationResponse])
async def list_notifications(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> list:
    # A16: só o nível diário (vencimentos/atraso/saldo negativo — já barato,
    # uma consulta agregada de saldos e as listagens de vencimento) roda a
    # cada abertura da tela, para o usuário ver isso na hora. Os níveis
    # semanal e mensal fazem bem mais trabalho (hábitos de consumo, resumo
    # de orçamento do mês inteiro, projeção de metas) e já rodam sozinhos
    # pelo job agendado (`run_weekly_job`/`run_monthly_job` em
    # scheduler.py) — repeti-los a CADA GET /notifications, como antes,
    # significava refazer essas consultas pesadas a cada abertura da tela,
    # sem nenhum alerta novo para mostrar na maioria das vezes.
    notifications = await service.generate_alerts(current_user.id)
    await db.commit()
    return notifications


@router.post("/notifications/run-weekly", response_model=list[NotificationResponse])
async def run_weekly_alerts(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> list:
    notifications = await service.generate_weekly_alerts(current_user.id)
    await db.commit()
    return notifications


@router.post("/notifications/run-monthly", response_model=list[NotificationResponse])
async def run_monthly_alerts(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> list:
    notifications = await service.generate_monthly_alerts(current_user.id)
    await db.commit()
    return notifications


@router.post("/notifications/{notification_id}/read", response_model=NotificationResponse)
async def mark_notification_read(
    notification_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
):
    notification = await service.mark_read(current_user.id, notification_id)
    await db.commit()
    return notification


@router.get("/notifications/preferences", response_model=NotificationPreferenceResponse)
async def get_notification_preferences(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
):
    preference = await service.get_preferences(current_user.id)
    await db.commit()
    return preference


@router.put("/notifications/preferences", response_model=NotificationPreferenceResponse)
async def update_notification_preferences(
    payload: NotificationPreferenceUpdateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
):
    # A17: só repassa os campos que vieram de verdade no corpo da
    # requisição (`model_fields_set`) — inclusive quando o valor enviado é
    # `null` (ex.: apagar o horário silencioso). Omitir um campo aqui
    # mantém `_UNSET` no serviço, que não toca no valor já salvo.
    fields = payload.model_dump(include=payload.model_fields_set)
    preference = await service.update_preferences(current_user.id, **fields)
    await db.commit()
    return preference
