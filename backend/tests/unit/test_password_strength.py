import pytest

from app.modules.identity.schemas import _validate_password_strength


def test_accepts_non_ascii_letter_as_the_special_character():
    """Regressão A6: a UI (register.rs) conta qualquer caractere fora de
    a-z/A-Z/0-9 (incluindo letras acentuadas) como "especial" via
    `!c.is_ascii_alphanumeric()`. O backend usava `\\w` do Python, que
    reconhece letras Unicode como "ç" como caractere de palavra — ou seja,
    NÃO como especial — discordando da UI: a tela marcava "Segredo1ç" como
    válida e a API recusava com 422."""
    assert _validate_password_strength("Segredo1ç") == "Segredo1ç"


def test_rejects_password_without_any_special_character():
    with pytest.raises(ValueError, match="caractere especial"):
        _validate_password_strength("Segredo12345")


def test_rejects_non_ascii_digit_as_satisfying_the_digit_requirement():
    """`\\d` do Python reconhece dígitos Unicode (ex.: superescritos,
    outros sistemas numéricos) que a UI não considera dígito
    (`char::is_ascii_digit`). "١" (dígito arábico-índico para 1) não deve
    bastar para satisfazer a exigência de dígito."""
    with pytest.raises(ValueError, match="dígito"):
        _validate_password_strength("Segredo١!")
