import statistics
from dataclasses import dataclass
from decimal import Decimal

MIN_HISTORY_MONTHS = 2


@dataclass(frozen=True)
class ForecastPoint:
    expected: Decimal
    lower: Decimal
    upper: Decimal


def moving_average_forecast(history: list[Decimal]) -> ForecastPoint | None:
    """Baseline simples: média móvel do histórico com banda de incerteza de
    +/- um desvio padrão populacional. Não é uma previsão de IA — é estatística
    descritiva sobre dados reais. Exige histórico mínimo para evitar previsão
    sobre poucos pontos."""
    if len(history) < MIN_HISTORY_MONTHS:
        return None

    cents = Decimal("0.01")
    mean = (sum(history, Decimal("0")) / len(history)).quantize(cents)
    stdev = Decimal(str(statistics.pstdev([float(v) for v in history]))).quantize(cents)

    lower = mean - stdev
    if lower < 0:
        lower = Decimal("0")

    return ForecastPoint(expected=mean, lower=lower, upper=mean + stdev)
