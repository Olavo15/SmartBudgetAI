import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ops.models import SchedulerRun


class SchedulerRunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def start(self, job_id: str, started_at: datetime) -> SchedulerRun:
        run = SchedulerRun(job_id=job_id, started_at=started_at, status="running")
        self._session.add(run)
        await self._session.flush()
        return run

    async def finish(
        self, run_id: uuid.UUID, finished_at: datetime, status: str, error_message: str | None = None
    ) -> None:
        run = await self._session.get(SchedulerRun, run_id)
        if run is None:
            return
        run.finished_at = finished_at
        run.status = status
        run.error_message = error_message

    async def list_recent(self, limit: int = 50) -> list[SchedulerRun]:
        result = await self._session.execute(
            select(SchedulerRun).order_by(SchedulerRun.started_at.desc()).limit(limit)
        )
        return list(result.scalars().all())
