import asyncio
import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


# D7: Argon2 é deliberadamente lento (é a proteção contra força bruta) — na
# casa de dezenas de milissegundos por chamada, tempo suficiente para
# travar o event loop inteiro (único) do processo asyncio a cada hash ou
# verificação de senha, inclusive bloqueando TODAS as outras requisições
# concorrentes (de qualquer usuário) enquanto isso. `asyncio.to_thread` roda
# a chamada síncrona num thread à parte, sem bloquear o loop.
async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, password_hash: str) -> bool:
    return await asyncio.to_thread(verify_password, password, password_hash)


# D7: hash de senha válido (mas de uma senha que ninguém usa) para gastar o
# MESMO tempo de verificação quando o e-mail não existe — sem isso,
# `authenticate` só chamava `verify_password` quando o usuário existia
# (curto-circuito do `or`), e a diferença de tempo entre "e-mail não existe"
# (resposta quase instantânea) e "e-mail existe, senha errada" (tempo do
# Argon2) deixava enumerar contas por e-mail só medindo a latência da
# resposta.
_DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def generate_challenge_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


_RECOVERY_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # sem 0/O/1/I, difíceis de distinguir


def generate_recovery_codes(count: int = 10) -> list[str]:
    """A9: códigos de recuperação de MFA — formato "XXXX-XXXX" (fácil de
    digitar/ler numa emergência), gerados com `secrets.choice` (não
    `random`) e sem caracteres ambíguos (0/O, 1/I)."""
    codes = []
    for _ in range(count):
        raw = "".join(secrets.choice(_RECOVERY_CODE_ALPHABET) for _ in range(8))
        codes.append(f"{raw[:4]}-{raw[4:]}")
    return codes

