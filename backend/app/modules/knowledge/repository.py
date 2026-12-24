import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.knowledge.models import EconomicIndicatorPoint, KnowledgeChunk, KnowledgeDocument


class EconomicIndicatorRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, point: EconomicIndicatorPoint) -> None:
        self._session.add(point)

    async def get_by_series_and_date(
        self, series_code: str, reference_date: date
    ) -> EconomicIndicatorPoint | None:
        result = await self._session.execute(
            select(EconomicIndicatorPoint).where(
                EconomicIndicatorPoint.series_code == series_code,
                EconomicIndicatorPoint.reference_date == reference_date,
            )
        )
        return result.scalar_one_or_none()

    async def upsert(
        self,
        series_code: str,
        series_name: str,
        reference_date: date,
        value: Decimal,
        unit: str,
        source: str,
        fetched_at: datetime,
    ) -> tuple[EconomicIndicatorPoint, bool]:
        """Upsert atômico por (series_code, reference_date) — mesma técnica
        usada para corrigir a corrida em ForecastSnapshot/NotificationPreference.
        Evita o check-then-act (SELECT seguido de INSERT) que permitia
        IntegrityError quando duas execuções do job de refresh se sobrepõem."""
        stmt = (
            pg_insert(EconomicIndicatorPoint)
            .values(
                series_code=series_code,
                series_name=series_name,
                reference_date=reference_date,
                value=value,
                unit=unit,
                source=source,
                fetched_at=fetched_at,
            )
            .on_conflict_do_nothing(index_elements=["series_code", "reference_date"])
            .returning(EconomicIndicatorPoint.id)
        )
        result = await self._session.execute(stmt)
        inserted_id = result.scalar_one_or_none()
        point = await self.get_by_series_and_date(series_code, reference_date)
        assert point is not None
        return point, inserted_id is not None

    async def latest_per_series(self) -> list[EconomicIndicatorPoint]:
        result = await self._session.execute(
            select(EconomicIndicatorPoint)
            .distinct(EconomicIndicatorPoint.series_code)
            .order_by(EconomicIndicatorPoint.series_code, EconomicIndicatorPoint.reference_date.desc())
        )
        return list(result.scalars().all())


class KnowledgeDocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, document: KnowledgeDocument) -> None:
        self._session.add(document)

    async def get_by_source_and_title(self, source: str, title: str) -> KnowledgeDocument | None:
        result = await self._session.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.source == source, KnowledgeDocument.title == title
            )
        )
        return result.scalar_one_or_none()


class KnowledgeChunkRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, chunk: KnowledgeChunk) -> None:
        self._session.add(chunk)

    async def search(self, query: str, limit: int) -> list[tuple[KnowledgeChunk, KnowledgeDocument, float]]:
        tsquery = func.plainto_tsquery("portuguese", query)
        rank = func.ts_rank(KnowledgeChunk.search_vector, tsquery).label("rank")
        result = await self._session.execute(
            select(KnowledgeChunk, KnowledgeDocument, rank)
            .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
            .where(KnowledgeChunk.search_vector.op("@@")(tsquery))
            .order_by(rank.desc())
            .limit(limit)
        )
        return [(chunk, document, float(score)) for chunk, document, score in result.all()]
