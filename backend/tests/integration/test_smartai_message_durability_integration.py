"""Regressão A14: a mensagem do usuário precisa sobreviver mesmo quando o
modelo falha/demora — sem precisar de um Ollama real, já que o que está
sob teste é o comportamento de commit do ChatService, não a qualidade da
resposta do modelo (ver test_smartai_chat_integration.py, marcado
`@pytest.mark.llm`, para os testes que exigem Ollama de verdade)."""

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.modules.identity.service import IdentityService
from app.modules.smartai.domain import ChatTurn, MessageRole
from app.modules.smartai.models import Message
from app.modules.smartai.service import ChatService


class _BoomOrchestrator:
    async def handle_message(self, user_id, history, user_message):
        raise RuntimeError("modelo não respondeu a tempo")


@pytest.mark.asyncio
async def test_user_message_survives_when_the_model_call_fails(engine: AsyncEngine):
    """A14: a versão antiga só dava `flush()` na mensagem do usuário e
    mantinha a transação aberta durante toda a chamada ao modelo — se o
    modelo falhasse (timeout, erro de rede), a exceção se propagava sem
    nunca ter commitado nada, e a mensagem digitada pelo usuário sumia.
    Agora o commit acontece ANTES de chamar o modelo, então ela sobrevive
    mesmo quando a chamada ao modelo (aqui, propositalmente) falha."""
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with session_factory() as setup:
        identity = IdentityService(setup)
        user = await identity.register("smartai-durability@example.com", "s3nha-forte", "Teste")
        user_id = user.id
        await setup.commit()

    async with session_factory() as session:
        chat = ChatService(session)
        conversation = await chat.start_conversation(user_id)
        conversation_id = conversation.id
        await session.commit()

    async with session_factory() as session:
        chat = ChatService(session)
        chat._orchestrator = _BoomOrchestrator()
        with pytest.raises(RuntimeError):
            await chat.send_message(user_id, conversation_id, "Quanto eu gastei esse mês?")
        # Não dá pra commitar de novo aqui (a sessão já comitou e falhou
        # dentro da mesma "requisição") — fecha sem tentar.
        await session.close()

    # Conexão TOTALMENTE independente — prova que o commit anterior foi de
    # verdade, não um efeito só visível dentro da mesma sessão/transação.
    async with session_factory() as verification:
        from sqlalchemy import select

        result = await verification.execute(
            select(Message).where(Message.conversation_id == conversation_id)
        )
        messages = result.scalars().all()
        assert len(messages) == 1
        assert messages[0].content == "Quanto eu gastei esse mês?"


@pytest.mark.asyncio
async def test_history_sent_to_model_is_capped_in_count_and_length(engine: AsyncEngine):
    """A14: só as últimas 20 mensagens, cada uma truncada a 2000
    caracteres — sem isso, uma conversa longa reenviava tudo a cada nova
    mensagem, aumentando o tempo de inferência (e o risco de timeout) sem
    limite."""
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with session_factory() as setup:
        identity = IdentityService(setup)
        user = await identity.register("smartai-history-cap@example.com", "s3nha-forte", "Teste")
        user_id = user.id
        chat = ChatService(setup)
        conversation = await chat.start_conversation(user_id)
        conversation_id = conversation.id
        await setup.commit()

    async with session_factory() as session:
        chat = ChatService(session)
        # 25 mensagens antigas (> _MAX_HISTORY_MESSAGES) para a conversa já
        # ter mais histórico do que o limite antes da mensagem desta
        # chamada — a última delas (a mais recente, portanto dentro da
        # janela das 20 últimas) é propositalmente longa, pra provar o
        # truncamento por tamanho também.
        for i in range(24):
            message = Message(conversation_id=conversation_id, role=MessageRole.USER, content=f"mensagem antiga {i}")
            chat._messages.add(message)
        chat._messages.add(
            Message(conversation_id=conversation_id, role=MessageRole.USER, content="y" * 5000)
        )
        await session.flush()
        await session.commit()

    captured_history = {}

    class _CapturingOrchestrator:
        async def handle_message(self, user_id, history, user_message):
            captured_history["history"] = history
            return ChatTurn(reply="ok")

    async with session_factory() as session:
        chat = ChatService(session)
        chat._orchestrator = _CapturingOrchestrator()
        await chat.send_message(user_id, conversation_id, "mensagem nova")
        await session.commit()

    history = captured_history["history"]
    assert len(history) == 20
    assert all(len(item["content"]) <= 2000 for item in history)
    # A última mensagem antiga (a de 5000 "y"s) cai dentro da janela das 20
    # últimas — precisa ter sido truncada para exatamente 2000.
    assert any(item["content"] == "y" * 2000 for item in history)


@pytest.mark.asyncio
async def test_list_for_conversation_paginates_by_keyset_cursor(engine: AsyncEngine):
    """D4: list_for_conversation baixava a conversa inteira de uma vez —
    agora aceita um cursor por keyset (created_at, id), em ordem
    cronológica (mais antiga primeiro, igual ao comportamento sem
    paginação)."""
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with session_factory() as setup:
        identity = IdentityService(setup)
        user = await identity.register("smartai-page@example.com", "s3nha-forte", "Teste")
        chat = ChatService(setup)
        conversation = await chat.start_conversation(user.id)
        conversation_id = conversation.id
        for i in range(5):
            chat._messages.add(Message(conversation_id=conversation_id, role=MessageRole.USER, content=f"msg {i}"))
        await setup.commit()

    async with session_factory() as session:
        chat = ChatService(session)
        first_page = await chat._messages.list_for_conversation(conversation_id, limit=2)
        assert [m.content for m in first_page] == ["msg 0", "msg 1"]

        cursor = (first_page[-1].created_at, first_page[-1].id)
        second_page = await chat._messages.list_for_conversation(conversation_id, before=cursor, limit=2)
        assert [m.content for m in second_page] == ["msg 2", "msg 3"]

        third_page = await chat._messages.list_for_conversation(
            conversation_id, before=(second_page[-1].created_at, second_page[-1].id), limit=2
        )
        assert [m.content for m in third_page] == ["msg 4"]
