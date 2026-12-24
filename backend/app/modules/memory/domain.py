from app.core.errors import ValidationAppError

MAX_KEY_LENGTH = 200
MAX_VALUE_LENGTH = 1000


def normalize_fact(kind: str, key: str, value: str) -> tuple[str, str, str]:
    kind = kind.strip().lower()
    key = key.strip()
    value = value.strip()
    if not kind:
        raise ValidationAppError("O tipo do fato é obrigatório.")
    if not key:
        raise ValidationAppError("A chave do fato é obrigatória.")
    if not value:
        raise ValidationAppError("O valor do fato é obrigatório.")
    if len(key) > MAX_KEY_LENGTH:
        raise ValidationAppError(f"A chave do fato deve ter no máximo {MAX_KEY_LENGTH} caracteres.")
    if len(value) > MAX_VALUE_LENGTH:
        raise ValidationAppError(f"O valor do fato deve ter no máximo {MAX_VALUE_LENGTH} caracteres.")
    return kind, key, value
