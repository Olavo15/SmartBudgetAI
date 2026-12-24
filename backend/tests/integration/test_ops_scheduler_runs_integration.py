"""D6: registro de execução dos jobs do agendador (ver app/scheduler.py,
função `_tracked`) — sem isto, um job que silenciosamente deixa de rodar
só seria percebido pela AUSÊNCIA de um efeito esperado, nunca por um sinal
direto."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ops.repository import SchedulerRunRepository


@pytest.mark.asyncio
async def test_start_and_finish_records_a_successful_run(db_session: AsyncSession):
    repo = SchedulerRunRepository(db_session)
    started_at = datetime.now(timezone.utc)

    run = await repo.start("proactive-daily", started_at)
    await repo.finish(run.id, started_at + timedelta(seconds=5), status="success")
    await db_session.flush()

    [recent] = await repo.list_recent()
    assert recent.job_id == "proactive-daily"
    assert recent.status == "success"
    assert recent.finished_at is not None
    assert recent.error_message is None


@pytest.mark.asyncio
async def test_finish_records_failure_with_error_message(db_session: AsyncSession):
    repo = SchedulerRunRepository(db_session)
    started_at = datetime.now(timezone.utc)

    run = await repo.start("knowledge-refresh", started_at)
    await repo.finish(run.id, started_at, status="failure", error_message="Banco Central indisponível")
    await db_session.flush()

    [recent] = await repo.list_recent()
    assert recent.status == "failure"
    assert recent.error_message == "Banco Central indisponível"


@pytest.mark.asyncio
async def test_list_recent_orders_by_started_at_descending(db_session: AsyncSession):
    repo = SchedulerRunRepository(db_session)
    base = datetime.now(timezone.utc)

    oldest = await repo.start("auth-records-cleanup", base - timedelta(hours=2))
    await repo.finish(oldest.id, base - timedelta(hours=2), status="success")
    newest = await repo.start("auth-records-cleanup", base)
    await repo.finish(newest.id, base, status="success")
    await db_session.flush()

    runs = await repo.list_recent()
    assert [r.id for r in runs] == [newest.id, oldest.id]


@pytest.mark.asyncio
async def test_list_recent_respects_limit(db_session: AsyncSession):
    repo = SchedulerRunRepository(db_session)
    base = datetime.now(timezone.utc)
    for i in range(5):
        run = await repo.start("proactive-weekly", base - timedelta(minutes=i))
        await repo.finish(run.id, base - timedelta(minutes=i), status="success")
    await db_session.flush()

    runs = await repo.list_recent(limit=2)
    assert len(runs) == 2
