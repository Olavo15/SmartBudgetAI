"""Limitação de tentativas por janela fixa, usando Redis (já provisionado
para o projeto mas sem nenhum consumidor até agora). Usado para reduzir
força bruta em /auth/login e abuso/enumeração em /auth/register e
/auth/password-reset/start."""

import asyncio
import logging
from functools import lru_cache

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.errors import TooManyRequestsError

logger = logging.getLogger("app.rate_limit")


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


async def _incr_with_guaranteed_ttl(key: str, window_seconds: int) -> int | None:
    """Incrementa `key`, garantindo que ela NUNCA fique sem TTL.

    A9/A10: fazer `INCR` e só então `EXPIRE` (como antes) deixa uma janela
    entre as duas chamadas em que a chave já existe sem expiração — uma
    queda do processo (ou do Redis) bem nesse meio tempo trava `key` como
    bloqueada para sempre, já que nenhum código futuro vai re-expirá-la.
    `SET key 0 EX window NX` cria a chave (só se ela ainda não existir) já
    COM o TTL, numa única operação atômica; o `INCR` seguinte nunca lida
    com uma chave "nova" sem expiração — na pior das hipóteses, ela já
    nasceu com TTL antes de qualquer incremento ser possível."""
    try:
        client = get_redis()
        await client.set(key, 0, ex=window_seconds, nx=True)
        return await client.incr(key)
    except (RedisError, OSError):
        logger.warning("Rate limit indisponível (Redis fora do ar) — seguindo sem limitar: %s", key)
        return None


async def enforce_rate_limit(key: str, max_attempts: int, window_seconds: int) -> None:
    """Incrementa o contador de `key` e levanta `TooManyRequestsError` se
    ultrapassar `max_attempts` dentro de `window_seconds`. Cada chamada conta
    como uma tentativa, independente do resultado dela.

    Rate limiting é defesa em profundidade, não a própria autenticação: se o
    Redis estiver fora do ar, falha ABERTO (loga e deixa passar) em vez de
    derrubar login/registro/reset inteiros por causa de uma dependência que,
    antes desta sessão, não existia no caminho de autenticação."""
    count = await _incr_with_guaranteed_ttl(key, window_seconds)
    if count is None:
        return
    if count > max_attempts:
        try:
            ttl = await get_redis().ttl(key)
        except (RedisError, OSError):
            ttl = None
        retry_after = ttl if ttl and ttl > 0 else window_seconds
        raise TooManyRequestsError(f"Muitas tentativas. Tente novamente em {retry_after} segundos.")


async def apply_progressive_delay(
    key: str, window_seconds: int, base_delay_seconds: float, max_delay_seconds: float
) -> None:
    """Alternativa ao bloqueio total (ver `enforce_rate_limit`) para chaves
    que identificam a VÍTIMA, não o atacante — como o e-mail digitado num
    login (A10): um bloqueio rígido por e-mail é uma arma de negação de
    serviço gratuita, já que BASTA SABER o e-mail de alguém (não a senha)
    para impedi-lo de entrar, mandando algumas tentativas erradas a cada
    janela. Em vez de recusar a tentativa, atrasa a resposta de forma
    crescente a cada tentativa nova na janela — continua desencorajando
    força bruta (cada tentativa fica mais lenta), mas o dono da conta,
    sabendo a senha certa, sempre consegue entrar, só que mais devagar."""
    count = await _incr_with_guaranteed_ttl(key, window_seconds)
    if count is None or count <= 1:
        return
    delay = min(base_delay_seconds * (count - 1), max_delay_seconds)
    if delay > 0:
        await asyncio.sleep(delay)


async def reset_rate_limit(key: str) -> None:
    try:
        await get_redis().delete(key)
    except (RedisError, OSError):
        logger.warning("Rate limit indisponível (Redis fora do ar) ao tentar resetar: %s", key)
