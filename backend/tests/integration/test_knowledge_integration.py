from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.knowledge.client import BcbClient
from app.modules.knowledge.models import KnowledgeChunk, KnowledgeDocument
from app.modules.knowledge.service import KnowledgeService


@pytest.mark.external
@pytest.mark.asyncio
async def test_refresh_indicators_fetches_real_data(db_session: AsyncSession, require_bcb):
    knowledge = KnowledgeService(db_session)

    points = await knowledge.refresh_indicators(last_n=1)

    assert len(points) == 4
    series_codes = {p.series_code for p in points}
    assert series_codes == {"432", "433", "4389", "1"}
    for point in points:
        assert point.value != Decimal("0")


@pytest.mark.external
@pytest.mark.asyncio
async def test_refresh_indicators_is_idempotent(db_session: AsyncSession, require_bcb):
    knowledge = KnowledgeService(db_session)

    await knowledge.refresh_indicators(last_n=1)
    first_count = len(await knowledge.latest_indicators())

    await knowledge.refresh_indicators(last_n=1)
    second_count = len(await knowledge.latest_indicators())

    assert first_count == second_count == 4


@pytest.mark.external
@pytest.mark.asyncio
async def test_search_returns_chunk_with_source_and_date(db_session: AsyncSession, require_bcb):
    knowledge = KnowledgeService(db_session)
    await knowledge.refresh_indicators(last_n=1)

    results = await knowledge.search("selic")

    assert results
    assert any("Selic" in r.content for r in results)
    assert all(r.source == "bcb_sgs" for r in results)
    assert all(r.url is not None for r in results)
    assert all(r.published_at is not None for r in results)


@pytest.mark.external
@pytest.mark.asyncio
async def test_fetch_series_1_with_last_n_1_does_not_fail(require_bcb):
    """Regressão: a série "1" (dólar comercial) da API real do BCB fica
    presa respondendo 304 especificamente para `ultimos/1`, por um bug de
    cache na borda deles (ver comentário em app/modules/knowledge/client.py).
    `BcbClient.fetch_series` precisa continuar funcionando mesmo assim."""
    client = BcbClient()

    points = await client.fetch_series("1", last_n=1)

    assert len(points) == 1
    assert points[0][1] != Decimal("0")


@pytest.mark.asyncio
async def test_search_ranks_relevant_chunk_higher(db_session: AsyncSession):
    document = KnowledgeDocument(
        source="manual_test",
        title="Doc A",
        url=None,
        published_at=date(2026, 1, 1),
        fetched_at=datetime.now(timezone.utc),
    )
    db_session.add(document)
    await db_session.flush()
    db_session.add(KnowledgeChunk(document_id=document.id, content="A taxa Selic é o principal instrumento de política monetária."))
    db_session.add(KnowledgeChunk(document_id=document.id, content="O preço do dólar comercial variou nesta semana."))
    await db_session.flush()

    knowledge = KnowledgeService(db_session)
    results = await knowledge.search("Selic política monetária")

    assert results
    assert "Selic" in results[0].content
