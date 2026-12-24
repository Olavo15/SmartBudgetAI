import json
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rls_context import set_rls_user
from app.modules.smartai.domain import SYSTEM_PROMPT, ChatTurn, ToolInvocation
from app.modules.smartai.llm_client import OllamaClient
from app.modules.smartai.tools import TOOL_SCHEMAS, execute_tool

MAX_TOOL_ROUNDS = 3


class Orchestrator:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._llm = OllamaClient()

    async def handle_message(
        self, user_id: uuid.UUID, history: list[dict[str, Any]], user_message: str
    ) -> ChatTurn:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history,
            {"role": "user", "content": user_message},
        ]
        tool_invocations: list[ToolInvocation] = []

        for _ in range(MAX_TOOL_ROUNDS):
            # A14: nenhuma consulta foi feita nesta sessão desde o commit do
            # round anterior (ou desde o `set_rls_user` que antecede a
            # primeira chamada, em `service.py`), então a conexão do pool já
            # está liberada ANTES de esperar até `ollama_request_timeout_seconds`
            # (60s) pelo modelo. Sem isto, uma transação ficava aberta — e uma
            # conexão do pool, presa — pelos até 240s de uma conversa com 3
            # rodadas de ferramentas, podendo esgotar o pool com poucas
            # conversas lentas simultâneas.
            assistant_message = await self._llm.chat(messages, tools=TOOL_SCHEMAS)
            raw_tool_calls = assistant_message.get("tool_calls") or []

            if not raw_tool_calls:
                return ChatTurn(
                    reply=assistant_message.get("content", "").strip(),
                    tool_invocations=tool_invocations,
                )

            messages.append(assistant_message)

            # O `SET LOCAL` da RLS não sobrevive ao commit do round anterior
            # (vale só até o fim da transação) — refixa aqui, pouco antes do
            # primeiro uso do banco neste round.
            await set_rls_user(self._session, user_id)

            for index, call in enumerate(raw_tool_calls):
                function = call.get("function", {})
                name = function.get("name", "")
                arguments = function.get("arguments") or {}
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except json.JSONDecodeError:
                        arguments = {}

                call_id = call.get("id") or f"call_{index}"
                result = await execute_tool(name, arguments, user_id, self._session)

                tool_invocations.append(ToolInvocation(call_id=call_id, name=name, arguments=arguments))
                messages.append(
                    {"role": "tool", "content": json.dumps(result, ensure_ascii=False), "name": name}
                )

            # Libera a conexão antes da próxima espera pelo modelo. Todas as
            # ferramentas em `tools.py` são somente leitura, então não há
            # nada para perder ao fechar a transação aqui.
            await self._session.commit()

        # Esgotou as rodadas de ferramentas: pede uma resposta final sem permitir nova chamada.
        final_message = await self._llm.chat(messages)
        return ChatTurn(reply=final_message.get("content", "").strip(), tool_invocations=tool_invocations)
