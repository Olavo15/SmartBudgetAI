from cryptography.fernet import Fernet

from app.core.config import Settings
from app.core.crypto import decrypt_secret, encrypt_secret


def test_round_trip_with_default_settings():
    assert decrypt_secret(encrypt_secret("meu-segredo-totp")) == "meu-segredo-totp"


def test_round_trip_with_an_explicit_mfa_encryption_key(monkeypatch):
    key = Fernet.generate_key().decode("utf-8")
    monkeypatch.setattr(
        "app.core.crypto.get_settings",
        lambda: Settings(mfa_encryption_keys=[key]),
    )
    assert decrypt_secret(encrypt_secret("outro-segredo")) == "outro-segredo"


def test_rotating_keys_can_still_decrypt_secrets_encrypted_with_the_old_key(monkeypatch):
    """Regressão A9: a chave antiga precisa continuar decifrando segredos já
    existentes mesmo depois de uma chave nova ser adicionada na FRENTE da
    lista — sem isso, rotacionar a chave de criptografia do MFA trancaria
    toda conta com MFA ativado antes da rotação."""
    old_key = Fernet.generate_key().decode("utf-8")
    new_key = Fernet.generate_key().decode("utf-8")

    monkeypatch.setattr("app.core.crypto.get_settings", lambda: Settings(mfa_encryption_keys=[old_key]))
    ciphertext = encrypt_secret("segredo-antigo")

    # Rotação: a chave nova vai na FRENTE (cifra o que for novo a partir de
    # agora), mas a antiga continua na lista para decifrar o que já existe.
    monkeypatch.setattr(
        "app.core.crypto.get_settings", lambda: Settings(mfa_encryption_keys=[new_key, old_key])
    )
    assert decrypt_secret(ciphertext) == "segredo-antigo"


def test_new_encryptions_use_the_first_key_in_the_list(monkeypatch):
    key_a = Fernet.generate_key().decode("utf-8")
    key_b = Fernet.generate_key().decode("utf-8")

    monkeypatch.setattr("app.core.crypto.get_settings", lambda: Settings(mfa_encryption_keys=[key_a, key_b]))
    ciphertext = encrypt_secret("segredo-novo")

    # Só a chave A (primeira da lista) decifra o que acabou de ser cifrado.
    monkeypatch.setattr("app.core.crypto.get_settings", lambda: Settings(mfa_encryption_keys=[key_a]))
    assert decrypt_secret(ciphertext) == "segredo-novo"
