from collections.abc import AsyncGenerator
from urllib.parse import urlsplit, urlunsplit

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.rate_limit import get_redis
from app.core.rls import RLS_APP_ROLE, all_setup_statements
from app.database.base import Base
from app.modules.accounts import models as _accounts_models  # noqa: F401  (register metadata)
from app.modules.cards import models as _cards_models  # noqa: F401  (register metadata)
from app.modules.categorization import models as _categorization_models  # noqa: F401  (register metadata)
from app.modules.debts import models as _debts_models  # noqa: F401  (register metadata)
from app.modules.evaluation import models as _evaluation_models  # noqa: F401  (register metadata)
from app.modules.feedback import models as _feedback_models  # noqa: F401  (register metadata)
from app.modules.identity import models as _identity_models  # noqa: F401  (register metadata)
from app.modules.knowledge import models as _knowledge_models  # noqa: F401  (register metadata)
from app.modules.memory import models as _memory_models  # noqa: F401  (register metadata)
from app.modules.notifications import models as _notifications_models  # noqa: F401  (register metadata)
from app.modules.obligations import models as _obligations_models  # noqa: F401  (register metadata)
from app.modules.ops import models as _ops_models  # noqa: F401  (register metadata)
from app.modules.payments import models as _payments_models  # noqa: F401  (register metadata)
from app.modules.planning import models as _planning_models  # noqa: F401  (register metadata)
from app.modules.smartai import models as _smartai_models  # noqa: F401  (register metadata)
from app.modules.transactions import models as _transactions_models  # noqa: F401  (register metadata)


def _test_database_url() -> str:
    base_url = get_settings().database_url
    return base_url.rsplit("/", 1)[0] + "/smartbudget_test"


def _test_app_database_url() -> str:
    """Mesmo banco de teste, mas autenticando como a role restrita por RLS
    (usada só pelos testes dedicados de RLS — ver test_rls_enforcement.py)."""
    parts = urlsplit(_test_database_url())
    password = get_settings().rls_app_password
    netloc = f"{RLS_APP_ROLE}:{password}@{parts.hostname}"
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


@pytest_asyncio.fixture
async def engine() -> AsyncGenerator[AsyncEngine, None]:
    # Function-scoped: pytest-asyncio gives each test its own event loop,
    # and asyncpg connections cannot be reused across event loops.
    test_engine = create_async_engine(_test_database_url())
    async with test_engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
        # Espelha a mesma role restrita + políticas de RLS do banco de
        # desenvolvimento (ver migração 407bd5db5161), para os testes
        # dedicados de RLS rodarem contra o mesmo regime de segurança. Os
        # testes que usam `db_session` (abaixo) continuam conectando como a
        # role dona das tabelas — RLS não se aplica a elas, de propósito:
        # essa fixture testa regra de negócio da camada de aplicação, uma
        # linha de defesa independente da policy do banco.
        for statement in all_setup_statements(get_settings().rls_app_password):
            await connection.execute(text(statement))
    yield test_engine
    await test_engine.dispose()


@pytest_asyncio.fixture
async def db_session(engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    connection = await engine.connect()
    transaction = await connection.begin()
    session_factory = async_sessionmaker(bind=connection, expire_on_commit=False)
    session = session_factory()

    try:
        yield session
    finally:
        await session.close()
        await transaction.rollback()
        await connection.close()


@pytest_asyncio.fixture
async def rls_session_factory(engine: AsyncEngine) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    """Fábrica de sessões conectando como a role restrita por RLS, para os
    testes dedicados de isolamento (test_rls_enforcement.py)."""
    rls_engine = create_async_engine(_test_app_database_url())
    yield async_sessionmaker(bind=rls_engine, expire_on_commit=False)
    await rls_engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def _fresh_rate_limit_redis_client() -> AsyncGenerator[None, None]:
    """`get_redis()` é cacheado (`lru_cache`) de propósito em produção, onde
    o processo roda num único event loop pela vida inteira. Pytest-asyncio
    dá a cada teste um event loop NOVO (escopo de função) — sem limpar o
    cache aqui, o cliente Redis guardado por um teste anterior fica preso a
    um loop já fechado, e qualquer teste que chame `enforce_rate_limit`
    quebra com "Event loop is closed"."""
    get_redis.cache_clear()
    yield
    get_redis.cache_clear()


@pytest_asyncio.fixture
async def require_ollama() -> None:
    """Pula testes que dependem de inferência real se o Ollama não estiver acessível."""
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(f"{settings.ollama_base_url}/api/tags")
            response.raise_for_status()
    except httpx.HTTPError:
        pytest.skip("Ollama não está disponível neste ambiente.")


@pytest_asyncio.fixture
async def require_bcb() -> None:
    """Pula testes que dependem da API real do Banco Central se ela não estiver acessível."""
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{settings.bcb_sgs_base_url}.432/dados/ultimos/1?formato=json")
            response.raise_for_status()
    except httpx.HTTPError:
        pytest.skip("API do Banco Central não está disponível neste ambiente.")
