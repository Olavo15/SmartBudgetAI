from typing import Any

import httpx

from app.core.config import get_settings


class LlmUnavailableError(Exception):
    """O servidor de inferência local (Ollama) não respondeu."""


class OllamaClient:
    def __init__(self) -> None:
        settings = get_settings()
        self._base_url = settings.ollama_base_url
        self._model = settings.ollama_model
        self._timeout = settings.ollama_request_timeout_seconds

    async def chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"model": self._model, "messages": messages, "stream": False}
        if tools:
            payload["tools"] = tools

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(f"{self._base_url}/api/chat", json=payload)
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LlmUnavailableError(str(exc)) from exc

        body = response.json()
        return body["message"]
