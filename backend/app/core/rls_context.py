import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def set_rls_user(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Define o usuário atual para as políticas de Row-Level Security nesta
    transação. `SET LOCAL ... = $1` não é aceito pelo protocolo (SET não
    suporta parâmetros via asyncpg), por isso usamos `set_config(..., true)`
    — o terceiro argumento `true` dá o mesmo escopo de `SET LOCAL`: vale só
    até o fim da transação/sessão corrente, nunca vaza para outra
    requisição mesmo com pool de conexões."""
    await session.execute(
        text("SELECT set_config('app.current_user_id', :user_id, true)"), {"user_id": str(user_id)}
    )
