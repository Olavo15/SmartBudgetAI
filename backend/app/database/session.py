from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

settings = get_settings()

# Conexão de runtime usa a role restrita por RLS (nunca a dona das tabelas) —
# ver app/core/rls.py. As migrações (Alembic) continuam usando
# settings.database_url diretamente, como a role dona.
engine = create_async_engine(
    settings.app_database_url(),
    pool_pre_ping=True,
    pool_size=20,
    max_overflow=20,
    pool_timeout=10,
)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
