import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SchedulerRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: str
    started_at: datetime
    finished_at: datetime | None
    status: str
    error_message: str | None
