"""Criptografia simétrica para segredos sensíveis guardados no banco (ex.:
secret TOTP de MFA).

A9: usa `settings.mfa_encryption_keys` (chave PRÓPRIA, independente de
`secret_key`) via `MultiFernet` — a primeira chave da lista cifra segredos
novos, mas decifrar tenta TODAS. Isso existe especificamente para rotação
de chave não ser um apagão: antes, com uma chave só derivada de
`secret_key`, trocar `secret_key} por QUALQUER motivo (ex.: incidente de
segurança sem nenhuma relação com MFA) tornava todo secret de MFA já
cadastrado indecifrável para sempre — toda conta com MFA ativado ficava
trancada, sem conserto. Sem `mfa_encryption_keys` configurada (ambientes
antigos/dev), cai de volta para derivar uma única chave de `secret_key`,
preservando o comportamento anterior."""

import base64
import hashlib

from cryptography.fernet import Fernet, MultiFernet

from app.core.config import get_settings


def _derive_key_from_secret(secret_key: str) -> bytes:
    return base64.urlsafe_b64encode(hashlib.sha256(secret_key.encode("utf-8")).digest())


def _multi_fernet() -> MultiFernet:
    settings = get_settings()
    if settings.mfa_encryption_keys:
        keys = [Fernet(key.encode("utf-8")) for key in settings.mfa_encryption_keys]
    else:
        keys = [Fernet(_derive_key_from_secret(settings.secret_key))]
    return MultiFernet(keys)


def encrypt_secret(plaintext: str) -> str:
    return _multi_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    return _multi_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
