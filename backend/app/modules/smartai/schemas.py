import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.modules.smartai.domain import MessageRole


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    created_at: datetime


class MessageCreateRequest(BaseModel):
    content: str


class ToolCallInfo(BaseModel):
    name: str
    arguments: dict


class MessageResponse(BaseModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    tool_calls: list[ToolCallInfo]
    created_at: datetime
