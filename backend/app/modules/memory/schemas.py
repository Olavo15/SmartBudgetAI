import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class MemoryFactCreateRequest(BaseModel):
    kind: str
    key: str
    value: str


class MemoryFactResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    key: str
    value: str
    source: str
    created_at: datetime
    updated_at: datetime
