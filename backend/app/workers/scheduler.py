"""D6: processo separado para o agendador (ver app/scheduler.py) — antes,
rodava em memória dentro do próprio processo da API. Um deploy, restart ou
crash da API no horário exato de um disparo (ex.: 08:00 UTC do dia 1, o
job mensal) simplesmente o perdia: não havia outro processo para rodá-lo
"depois". Como processo próprio, um crash/restart deste worker não afeta
a API (e vice-versa), e `misfire_grace_time` (ver app/scheduler.py) cobre
uma indisponibilidade razoável deste worker sem perder o disparo.

Rodar com: `python -m app.workers.scheduler` (ver docker-compose.yml,
serviço `scheduler`)."""

import asyncio
import logging
import signal

from app.core.config import validate_secrets_configured
from app.core.email import validate_email_provider_configured
from app.scheduler import create_scheduler

logger = logging.getLogger("app.workers.scheduler")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    # Mesmas validações de app/main.py — este processo também manda e-mail
    # (alertas) e também não pode subir com segredos padrão fora de dev.
    validate_email_provider_configured()
    validate_secrets_configured()

    scheduler = create_scheduler()
    scheduler.start()
    logger.info("Scheduler worker iniciado.")

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop_event.set)

    await stop_event.wait()
    logger.info("Encerrando scheduler worker...")
    scheduler.shutdown(wait=True)


if __name__ == "__main__":
    asyncio.run(main())
