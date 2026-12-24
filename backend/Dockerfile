FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml ./
RUN pip install --no-cache-dir -e .

COPY . .

RUN useradd --create-home --no-log-init appuser && chown -R appuser:appuser /app
USER appuser

# A10: sem `--proxy-headers`, `request.client.host` (usado no rate limit de
# login/registro, ver app/modules/identity/routes.py) é sempre o IP do
# proxy quando a API roda atrás de um — na prática, um único limite
# "global" para todo mundo, não um limite por cliente real. Com
# `--proxy-headers`, o Uvicorn só confia no cabeçalho X-Forwarded-For
# vindo de `FORWARDED_ALLOW_IPS` (padrão: só o próprio loopback do host,
# nunca aberto para qualquer IP) — configure essa variável com o IP/host
# do proxy reverso de verdade em produção.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips ${FORWARDED_ALLOW_IPS:-127.0.0.1}"]
