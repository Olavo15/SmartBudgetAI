import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.core.rls_context import set_rls_user
from app.modules.smartai.domain import MessageRole
from app.modules.smartai.models import Conversation, Message
from app.modules.smartai.orchestrator import Orchestrator
from app.modules.smartai.repository import ConversationRepository, MessageRepository

# A14: sem isso, o histórico inteiro de uma conversa longa era reenviado ao
# modelo a cada mensagem nova — tanto o número de mensagens quanto o
# tamanho de cada uma crescem sem limite, o que aumenta o tempo de
# inferência (e o risco de timeout) a cada troca.
_MAX_HISTORY_MESSAGES = 20
_MAX_MESSAGE_CHARS = 2000


class ChatService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._conversations = ConversationRepository(session)
        self._messages = MessageRepository(session)
        self._orchestrator = Orchestrator(session)

    async def get_conversation(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> Conversation:
        conversation = await self._conversations.get_by_id(conversation_id)
        if conversation is None:
            raise NotFoundError("Conversa não encontrada.")
        if conversation.user_id != user_id:
            raise ForbiddenError("Conversa não pertence ao usuário.")
        return conversation

    async def start_conversation(self, user_id: uuid.UUID) -> Conversation:
        conversation = Conversation(user_id=user_id)
        self._conversations.add(conversation)
        await self._db.flush()
        return conversation

    async def get_or_create_latest_conversation(self, user_id: uuid.UUID) -> Conversation:
        conversation = await self._conversations.get_latest_for_user(user_id)
        if conversation is not None:
            return conversation
        return await self.start_conversation(user_id)

    async def list_messages(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> list[Message]:
        await self.get_conversation(user_id, conversation_id)
        return await self._messages.list_for_conversation(conversation_id)

    async def send_message(self, user_id: uuid.UUID, conversation_id: uuid.UUID, content: str) -> Message:
        conversation = await self.get_conversation(user_id, conversation_id)

        # D4: busca só as últimas `_MAX_HISTORY_MESSAGES` DIRETO no banco —
        # antes, buscava a conversa INTEIRA e cortava em Python; esse SELECT
        # crescia para sempre junto com o tamanho da conversa, mesmo só as
        # últimas N importando para o contexto enviado ao modelo.
        recent_messages = await self._messages.list_most_recent_for_conversation(
            conversation.id, _MAX_HISTORY_MESSAGES
        )
        history = [
            {"role": message.role.value, "content": message.content[:_MAX_MESSAGE_CHARS]}
            for message in recent_messages
        ]

        user_message = Message(conversation_id=conversation.id, role=MessageRole.USER, content=content)
        self._messages.add(user_message)
        # A14: commita a mensagem do usuário ANTES de chamar o modelo — a
        # versão antiga só dava `flush()` (visível dentro da transação,
        # mas não persistido de verdade) e mantinha a transação aberta
        # durante toda a inferência (até 240s). Se o modelo não respondesse
        # a tempo do timeout do CLIENTE (15s), a exceção do lado do cliente
        # nunca chegava a commitar nada no servidor, e a mensagem digitada
        # pelo usuário sumia — ele via "Falha de rede" e precisava digitar
        # tudo de novo. Comitar aqui garante que a mensagem sobrevive
        # independente do modelo responder ou não.
        await self._db.commit()
        # `SET LOCAL`/`set_config(..., true)` vale só até o fim da
        # transação (ver app/core/rls_context.py) — o commit acima encerra
        # a transação em que `get_current_user` chamou `set_rls_user`, e a
        # próxima consulta (feita pelas ferramentas do SmartAI) abriria uma
        # transação NOVA sem `app.current_user_id` definido, caindo na
        # negação por padrão da RLS.
        await set_rls_user(self._db, user_id)

        turn = await self._orchestrator.handle_message(user_id, history, content)

        # A14: o orquestrador agora comita entre rodadas de ferramentas para
        # liberar a conexão do pool enquanto aguarda o modelo (ver
        # orchestrator.py) — o que também encerra a transação e, com ela, o
        # `SET LOCAL` da RLS. Refixa aqui incondicionalmente, antes de gravar
        # a resposta do assistente: é barato e correto mesmo quando o
        # orquestrador nunca comitou (zero rodadas de ferramentas).
        await set_rls_user(self._db, user_id)

        assistant_message = Message(
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content=turn.reply,
            tool_calls=[{"name": call.name, "arguments": call.arguments} for call in turn.tool_invocations]
            or None,
        )
        self._messages.add(assistant_message)
        await self._db.flush()
        return assistant_message
