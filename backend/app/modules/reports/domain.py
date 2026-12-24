from datetime import date

_MONTHS_PT = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
]


def month_label(reference: date) -> str:
    return f"{_MONTHS_PT[reference.month - 1]}/{reference.year}"
