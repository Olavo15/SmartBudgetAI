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
