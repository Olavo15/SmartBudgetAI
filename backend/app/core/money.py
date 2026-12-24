"""Tipos de validação compartilhados por todo schema que recebe valor
monetário/nome/moeda como entrada do usuário (A5).

Antes, cada módulo tinha seu próprio `Decimal`/`str` solto, sem limite de
dígitos/casas decimais nem de tamanho — e as colunas reais do banco são
`Numeric(18, 2)` (ver `app/modules/*/models.py`) e `String(120)`/`String(3)`.
Um valor fora desses limites (20 dígitos, nome de 121 caracteres, moeda de 5
letras, `0.004` com 3 casas decimais) não era recusado pelo Pydantic — ele
passava, e só estourava no banco como `DataError`/`IntegrityError`, viradas
em um 500 cru pelo FastAPI (em vez de um 422 legível). `0.004` em particular
nem chegava a estourar: o Postgres arredondava silenciosamente para `0.00`,
então um valor positivo digitado virava zero sem aviso nenhum.

Reaproveitado em todo módulo (accounts, transactions, cards, debts,
obligations, payments, planning, notifications) para nunca divergir dos
limites reais das colunas."""

from decimal import ROUND_DOWN, Decimal
from typing import Annotated

from pydantic import Field, StringConstraints


def split_amount(total: Decimal, parts: int) -> list[Decimal]:
    """Divide `total` em `parts` parcelas de centavos, preservando a soma
    exata — a divisão inteira nem sempre bate (ex.: R$100 em 3x), então o
    resíduo de centavos vai para as PRIMEIRAS parcelas em vez de deixar a
    última absorver qualquer coisa (ou, pior, deixar a soma divergir do
    total por arredondamento)."""
    if parts <= 0:
        raise ValueError("parts deve ser positivo.")
    cents = Decimal("0.01")
    base = (total / parts).quantize(cents, rounding=ROUND_DOWN)
    residual_units = int(((total - base * parts) / cents).to_integral_value())
    return [base + cents if index < residual_units else base for index in range(parts)]

# Espelha Numeric(18, 2) (ver app/modules/*/models.py) — usado em toda
# coluna monetária do sistema.
Money = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2)]

# Mesma precisão de Money, mas sem exigir positivo — usado em
# JournalLineRequest, cujas linhas são deliberadamente assinadas (débito
# positivo, crédito negativo).
SignedMoney = Annotated[Decimal, Field(max_digits=18, decimal_places=2)]

# Mesma precisão de Money, mas aceitando zero — usado em campos opcionais
# tipo "saldo inicial" (B10), onde zero é um "não informado" válido (ver
# LedgerService.create_account: `if initial_balance is not None and
# initial_balance != 0`), não um erro.
NonNegativeMoney = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]

# Espelha String(120) — usado em todo campo "nome" (conta, categoria,
# cartão, dívida, obrigação, meta etc.).
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]

# Espelha String(3) — códigos de moeda ISO 4217 (ex.: "BRL", "USD").
CurrencyCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=3, to_upper=True)
]

# Espelha String(255) — descrição livre de transação/compra/pagamento.
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
