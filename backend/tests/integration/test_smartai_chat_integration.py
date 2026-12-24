from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.identity.service import IdentityService
from app.modules.smartai.domain import MessageRole
from app.modules.smartai.service import ChatService

pytestmark = pytest.mark.llm


async def _make_user(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    return await identity.register(email, "s3nha-forte", "Teste")


@pytest.mark.asyncio
async def test_start_conversation_and_send_message_persists_history(db_session: AsyncSession, require_ollama: None):
    user = await _make_user(db_session, "chat-a@example.com")
    chat = ChatService(db_session)

    conversation = await chat.start_conversation(user.id)
    reply = await chat.send_message(user.id, conversation.id, "Oi, tudo bem?")

    assert reply.role == MessageRole.ASSISTANT
    assert reply.content.strip() != ""

    history = await chat.list_messages(user.id, conversation.id)
    assert [m.role for m in history] == [MessageRole.USER, MessageRole.ASSISTANT]


@pytest.mark.asyncio
async def test_balance_question_triggers_a_tool_call(db_session: AsyncSession, require_ollama: None):
    user = await _make_user(db_session, "chat-b@example.com")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    income = await ledger.create_account(user.id, "Salário", AccountType.INCOME)
    await ledger.post_entry(
        user.id,
        "Salário",
        date.today(),
        lines=[PostedLine(wallet.id, Decimal("1000.00")), PostedLine(income.id, Decimal("-1000.00"))],
    )

    chat = ChatService(db_session)
    conversation = await chat.start_conversation(user.id)
    reply = await chat.send_message(user.id, conversation.id, "Qual é o saldo das minhas contas?")

    assert reply.tool_calls is not None
    tool_names = [call["name"] for call in reply.tool_calls]
    assert "consultar_saldos" in tool_names


@pytest.mark.asyncio
async def test_get_or_create_latest_conversation_reuses_existing(db_session: AsyncSession):
    user = await _make_user(db_session, "chat-c@example.com")
    chat = ChatService(db_session)

    first = await chat.get_or_create_latest_conversation(user.id)
    second = await chat.get_or_create_latest_conversation(user.id)

    assert first.id == second.id
