import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ServiceUnavailableError
from app.database.session import get_db_session
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User
from app.modules.smartai.llm_client import LlmUnavailableError
from app.modules.smartai.models import Message
from app.modules.smartai.schemas import ConversationResponse, MessageCreateRequest, MessageResponse
from app.modules.smartai.service import ChatService

router = APIRouter(prefix="/ai", tags=["smartai"])


def get_chat_service(session: AsyncSession = Depends(get_db_session)) -> ChatService:
    return ChatService(session)


def _message_response(message: Message) -> MessageResponse:
    return MessageResponse(
        id=message.id,
        role=message.role,
        content=message.content,
        tool_calls=message.tool_calls or [],
        created_at=message.created_at,
    )


@router.post("/conversations", response_model=ConversationResponse, status_code=201)
async def start_conversation(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
) -> ConversationResponse:
    conversation = await service.start_conversation(current_user.id)
    await db.commit()
    return ConversationResponse.model_validate(conversation)


@router.get("/conversations/current", response_model=ConversationResponse)
async def get_current_conversation(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
) -> ConversationResponse:
    conversation = await service.get_or_create_latest_conversation(current_user.id)
    await db.commit()
    return ConversationResponse.model_validate(conversation)


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageResponse])
async def list_messages(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
) -> list[MessageResponse]:
    messages = await service.list_messages(current_user.id, conversation_id)
    return [_message_response(m) for m in messages]


@router.post("/conversations/{conversation_id}/messages", response_model=MessageResponse, status_code=201)
async def send_message(
    conversation_id: uuid.UUID,
    payload: MessageCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
) -> MessageResponse:
    try:
        message = await service.send_message(current_user.id, conversation_id, payload.content)
    except LlmUnavailableError as exc:
        raise ServiceUnavailableError(
            "O assistente está indisponível no momento. Tente novamente em instantes."
        ) from exc
    await db.commit()
    return _message_response(message)
