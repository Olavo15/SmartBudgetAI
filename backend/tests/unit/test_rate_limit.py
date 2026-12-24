import uuid

import pytest

from app.core.errors import TooManyRequestsError
from app.core.rate_limit import apply_progressive_delay, enforce_rate_limit, get_redis, reset_rate_limit


def _unique_key(prefix: str) -> str:
    return f"{prefix}:{uuid.uuid4()}"


@pytest.mark.asyncio
async def test_enforce_rate_limit_allows_up_to_the_limit_and_blocks_after():
    key = _unique_key("test_enforce")
    for _ in range(5):
        await enforce_rate_limit(key, max_attempts=5, window_seconds=60)

    with pytest.raises(TooManyRequestsError):
        await enforce_rate_limit(key, max_attempts=5, window_seconds=60)


@pytest.mark.asyncio
async def test_key_never_exists_without_a_ttl_even_on_the_very_first_call():
    """Regressão A10: antes, `INCR` criava a chave e só DEPOIS `EXPIRE` lhe
    dava um TTL — uma falha entre as duas chamadas deixava a chave viva
    para sempre. Agora o TTL nasce junto com a chave (`SET ... NX EX`),
    então mesmo logo após a primeira chamada ela já tem expiração."""
    key = _unique_key("test_ttl")
    await enforce_rate_limit(key, max_attempts=5, window_seconds=60)

    ttl = await get_redis().ttl(key)
    assert ttl is not None and ttl > 0


@pytest.mark.asyncio
async def test_reset_rate_limit_clears_the_counter():
    key = _unique_key("test_reset")
    for _ in range(5):
        await enforce_rate_limit(key, max_attempts=5, window_seconds=60)

    await reset_rate_limit(key)

    await enforce_rate_limit(key, max_attempts=5, window_seconds=60)


@pytest.mark.asyncio
async def test_progressive_delay_never_raises_even_after_many_attempts():
    """A10: ao contrário de `enforce_rate_limit`, isto NUNCA pode bloquear a
    tentativa — só atrasá-la — porque a chave aqui identifica a vítima
    (e-mail digitado no login), não o atacante; bloquear de verdade
    permitiria que qualquer um soubesse o e-mail de alguém para impedi-lo
    de entrar."""
    key = _unique_key("test_progressive_delay")
    for _ in range(10):
        await apply_progressive_delay(
            key, window_seconds=60, base_delay_seconds=0.01, max_delay_seconds=0.05
        )


@pytest.mark.asyncio
async def test_progressive_delay_caps_at_max_delay():
    key = _unique_key("test_progressive_delay_cap")
    for _ in range(20):
        await apply_progressive_delay(
            key, window_seconds=60, base_delay_seconds=0.01, max_delay_seconds=0.03
        )
    ttl = await get_redis().ttl(key)
    assert ttl is not None and ttl > 0
