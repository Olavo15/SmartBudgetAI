from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class TrackedSeries:
    series_code: str
    name: str
    unit: str


# Códigos reais do SGS (Sistema Gerenciador de Séries Temporais) do Banco
# Central do Brasil — https://api.bcb.gov.br/dados/serie/bcdata.sgs.<codigo>.
# Verificados manualmente: a escala e a periodicidade retornadas batem com a
# documentação pública de cada série.
TRACKED_SERIES: list[TrackedSeries] = [
    TrackedSeries(series_code="432", name="Meta Selic definida pelo Copom", unit="% a.a."),
    TrackedSeries(series_code="433", name="IPCA - variação mensal", unit="%"),
    TrackedSeries(series_code="4389", name="Taxa de juros - CDI", unit="% a.a."),
    TrackedSeries(series_code="1", name="Dólar comercial - venda", unit="R$"),
]


def build_indicator_sentence(series_name: str, reference_date: date, value: Decimal, unit: str) -> str:
    """Gera a frase indexável a partir do próprio dado real — nunca texto
    fabricado, só a transcrição determinística do ponto de dados."""
    return (
        f"Em {reference_date.strftime('%d/%m/%Y')}, o indicador \"{series_name}\" do Banco Central do Brasil "
        f"estava em {value} {unit}."
    )
