import json
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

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
            assistant_message = await self._llm.chat(messages, tools=TOOL_SCHEMAS)
            raw_tool_calls = assistant_message.get("tool_calls") or []

            if not raw_tool_calls:
                return ChatTurn(
                    reply=assistant_message.get("content", "").strip(),
                    tool_invocations=tool_invocations,
                )

            messages.append(assistant_message)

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

        # Esgotou as rodadas de ferramentas: pede uma resposta final sem permitir nova chamada.
        final_message = await self._llm.chat(messages)
        return ChatTurn(reply=final_message.get("content", "").strip(), tool_invocations=tool_invocations)
