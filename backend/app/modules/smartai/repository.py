import uuid
from datetime import datetime

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.smartai.models import Conversation, Message


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, conversation: Conversation) -> None:
        self._session.add(conversation)

    async def get_by_id(self, conversation_id: uuid.UUID) -> Conversation | None:
        result = await self._session.execute(
            select(Conversation).where(Conversation.id == conversation_id)
        )
        return result.scalar_one_or_none()

    async def get_latest_for_user(self, user_id: uuid.UUID) -> Conversation | None:
        result = await self._session.execute(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[Conversation]:
        result = await self._session.execute(
            select(Conversation).where(Conversation.user_id == user_id).order_by(Conversation.created_at)
        )
        return list(result.scalars().all())


class MessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, message: Message) -> None:
        self._session.add(message)

    async def list_for_conversation(
        self, conversation_id: uuid.UUID, before: tuple[datetime, uuid.UUID] | None = None, limit: int | None = None
    ) -> list[Message]:
        """D4: `before`/`limit` opcionais — paginação por keyset
        `(created_at, id)` (ordem cronológica, mais antiga primeiro).
        `limit=None` preserva o comportamento antigo (conversa inteira),
        usado pela tela de chat para mostrar o histórico completo."""
        stmt = select(Message).where(Message.conversation_id == conversation_id)
        if before is not None:
            stmt = stmt.where(tuple_(Message.created_at, Message.id) > tuple_(*before))
        stmt = stmt.order_by(Message.created_at, Message.id)
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def list_most_recent_for_conversation(self, conversation_id: uuid.UUID, limit: int) -> list[Message]:
        """D4: usado por ChatService.send_message para montar o contexto
        enviado ao modelo (A14 já limita a `_MAX_HISTORY_MESSAGES`) — antes,
        buscava a conversa INTEIRA e cortava as últimas N em Python; uma
        conversa longa fazia esse SELECT crescer para sempre a cada troca de
        mensagem, mesmo só as últimas N importando. Devolve em ordem
        cronológica (mais antiga primeiro), como `list_for_conversation`."""
        result = await self._session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
        )
        return list(reversed(result.scalars().all()))
