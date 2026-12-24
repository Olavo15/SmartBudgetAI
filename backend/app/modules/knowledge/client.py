import asyncio
from datetime import datetime
from decimal import Decimal

import httpx

from app.core.config import get_settings

# A infraestrutura de borda do Banco Central (Azure Front Door/BIG-IP) às
# vezes responde com um 304 preso em cache para uma URL específica — sem
# relação com cache do nosso lado (confirmado: acontece mesmo sem nenhum
# header condicional enviado por nós, e `?_=<cache-buster>` é rejeitado
# com 503 pelo WAF deles). Pedir `ultimos/{n}` com `n` diferente muda a
# URL/chave de cache o suficiente para sair do 304 preso, então depois de
# esgotar as tentativas com `last_n` original tentamos mais uma vez pedindo
# um ponto a mais e usamos só os `last_n` mais recentes.
_MAX_ATTEMPTS = 3
_RETRY_BACKOFF_SECONDS = 0.5


class KnowledgeSourceUnavailableError(Exception):
    """A fonte externa de dados (Banco Central do Brasil) não respondeu."""


class BcbClient:
    def __init__(self) -> None:
        settings = get_settings()
        self._base_url = settings.bcb_sgs_base_url
        self._timeout = settings.bcb_request_timeout_seconds

    async def fetch_series(self, series_code: str, last_n: int = 3) -> list[tuple[datetime, Decimal]]:
        try:
            items = await self._fetch(series_code, last_n)
        except KnowledgeSourceUnavailableError:
            items = (await self._fetch(series_code, last_n + 1))[-last_n:]

        points: list[tuple[datetime, Decimal]] = []
        for item in items:
            reference_date = datetime.strptime(item["data"], "%d/%m/%Y")
            points.append((reference_date, Decimal(item["valor"])))
        return points

    async def _fetch(self, series_code: str, last_n: int) -> list[dict]:
        url = f"{self._base_url}.{series_code}/dados/ultimos/{last_n}?formato=json"

        last_error: httpx.HTTPError | None = None
        for attempt in range(_MAX_ATTEMPTS):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.get(url)
                    response.raise_for_status()
                return response.json()
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < _MAX_ATTEMPTS - 1:
                    await asyncio.sleep(_RETRY_BACKOFF_SECONDS * (2**attempt))
        raise KnowledgeSourceUnavailableError(str(last_error)) from last_error
