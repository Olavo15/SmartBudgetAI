import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.knowledge.client import BcbClient
from app.modules.knowledge.domain import TRACKED_SERIES, build_indicator_sentence
from app.modules.knowledge.models import EconomicIndicatorPoint, KnowledgeChunk, KnowledgeDocument
from app.modules.knowledge.repository import (
    EconomicIndicatorRepository,
    KnowledgeChunkRepository,
    KnowledgeDocumentRepository,
)

SOURCE_BCB_SGS = "bcb_sgs"


@dataclass(frozen=True)
class SearchResult:
    content: str
    document_title: str
    source: str
    url: str | None
    published_at: date | None
    rank: float


class KnowledgeService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._indicators = EconomicIndicatorRepository(session)
        self._documents = KnowledgeDocumentRepository(session)
        self._chunks = KnowledgeChunkRepository(session)
        self._bcb = BcbClient()

    async def refresh_indicators(self, last_n: int = 3) -> list[EconomicIndicatorPoint]:
        """Busca os pontos mais recentes de cada série acompanhada na API real
        do Banco Central e grava de forma idempotente (upsert por série+data),
        incluindo um chunk de texto real gerado a partir do próprio dado."""
        fetched_at = datetime.now(timezone.utc)
        points: list[EconomicIndicatorPoint] = []

        for series in TRACKED_SERIES:
            for reference_datetime, value in await self._bcb.fetch_series(series.series_code, last_n):
                reference_date = reference_datetime.date()
                point, was_inserted = await self._indicators.upsert(
                    series_code=series.series_code,
                    series_name=series.name,
                    reference_date=reference_date,
                    value=value,
                    unit=series.unit,
                    source=SOURCE_BCB_SGS,
                    fetched_at=fetched_at,
                )
                points.append(point)
                if not was_inserted:
                    continue

                title = f"{series.name} em {reference_date.isoformat()}"
                document = await self._documents.get_by_source_and_title(SOURCE_BCB_SGS, title)
                if document is None:
                    document = KnowledgeDocument(
                        source=SOURCE_BCB_SGS,
                        title=title,
                        url=f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{series.series_code}/dados",
                        published_at=reference_date,
                        fetched_at=fetched_at,
                    )
                    self._documents.add(document)
                    await self._db.flush()
                    self._chunks.add(
                        KnowledgeChunk(
                            document_id=document.id,
                            content=build_indicator_sentence(series.name, reference_date, value, series.unit),
                        )
                    )

        await self._db.flush()
        return points

    async def latest_indicators(self) -> list[EconomicIndicatorPoint]:
        return await self._indicators.latest_per_series()

    async def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        results = await self._chunks.search(query, limit)
        return [
            SearchResult(
                content=chunk.content,
                document_title=document.title,
                source=document.source,
                url=document.url,
                published_at=document.published_at,
                rank=rank,
            )
            for chunk, document, rank in results
        ]
