import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError

from app.core.config import get_settings, validate_cors_configured, validate_secrets_configured
from app.core.email import validate_email_provider_configured
from app.core.errors import AppError

logger = logging.getLogger("app.errors")
from app.modules.accounts.routes import router as accounts_router
from app.modules.behavior.routes import router as behavior_router
from app.modules.cards.routes import router as cards_router
from app.modules.categorization.routes import router as categorization_router
from app.modules.debts.routes import router as debts_router
from app.modules.evaluation.routes import router as evaluation_router
from app.modules.feedback.routes import router as feedback_router
from app.modules.identity.routes import router as identity_router
from app.modules.knowledge.routes import router as knowledge_router
from app.modules.memory.routes import router as memory_router
from app.modules.notifications.routes import router as notifications_router
from app.modules.obligations.routes import router as obligations_router
from app.modules.ops.routes import router as ops_router
from app.modules.payments.routes import router as payments_router
from app.modules.planning.routes import router as planning_router
from app.modules.predictions.routes import router as predictions_router
from app.modules.smartai.routes import router as smartai_router
from app.modules.reports.routes import router as reports_router
from app.modules.transactions.routes import router as transactions_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    # B8: fora de desenvolvimento, recusa subir sem um provedor de e-mail de
    # verdade configurado — subir silenciosamente sem conseguir entregar
    # e-mails de redefinição de senha é o bug original, pior do que não subir.
    validate_email_provider_configured()
    # B12: fora de desenvolvimento, recusa subir sem a origem real do
    # frontend publicado em CORS_ALLOW_ORIGINS.
    validate_cors_configured()
    # A11: fora de desenvolvimento, recusa subir com SECRET_KEY/
    # RLS_APP_PASSWORD ainda no valor padrão público do repositório.
    validate_secrets_configured()
    # D6: o agendador NÃO roda mais dentro do processo da API — ver
    # app/workers/scheduler.py. Antes, um deploy/restart/crash da API no
    # horário exato de um job (ex.: 08:00 UTC do dia 1, o job mensal)
    # simplesmente o perdia: não havia nenhum outro processo para rodá-lo
    # "depois", e o próximo disparo só aconteceria no ciclo seguinte (um
    # mês depois, no caso do job mensal).
    yield


app = FastAPI(title="SmartBudget AI API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """A6: sem este handler, o 422 de validação do FastAPI/Pydantic cai no
    formato padrão (`{"detail": [...]}`), que inclui `input` — o valor
    bruto submetido, campo a campo. Para um campo de senha, isso é a senha
    em texto puro aparecendo direto na tela de erro. Aqui devolvemos o
    mesmo formato `{"error": {...}}` dos demais erros, com uma mensagem
    legível por campo e SEM nunca incluir `input`."""
    fields: dict[str, str] = {}
    for error in exc.errors():
        loc = [str(part) for part in error.get("loc", ()) if part != "body"]
        field_name = ".".join(loc) or "_"
        fields[field_name] = error.get("msg", "Valor inválido.")

    summary = "; ".join(f"{field}: {message}" for field, message in fields.items()) or "Dados inválidos."
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "validation_error", "message": summary, "fields": fields}},
    )


@app.exception_handler(DataError)
@app.exception_handler(IntegrityError)
async def database_constraint_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """A5: rede de segurança — a validação em app/core/money.py (Money,
    Name, CurrencyCode etc.) já deveria barrar qualquer valor fora dos
    limites reais das colunas antes de chegar aqui, mas se algo escapar
    (ex.: um campo novo que ainda não usa esses tipos, ou uma restrição do
    banco sem equivalente no schema), isso vira um 500 cru com o texto cru
    do driver (que pode incluir nomes de coluna/constraint) em vez de uma
    mensagem genérica e segura. Loga o detalhe real para investigação, mas
    nunca o expõe na resposta."""
    logger.exception("Erro de integridade/validação do banco não capturado pelo schema")
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_error",
                "message": "Dados inválidos.",
                "fields": {},
            }
        },
    )


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(identity_router, prefix="/api/v1")
app.include_router(accounts_router, prefix="/api/v1")
app.include_router(transactions_router, prefix="/api/v1")
app.include_router(obligations_router, prefix="/api/v1")
app.include_router(debts_router, prefix="/api/v1")
app.include_router(cards_router, prefix="/api/v1")
app.include_router(payments_router, prefix="/api/v1")
app.include_router(reports_router, prefix="/api/v1")
app.include_router(notifications_router, prefix="/api/v1")
app.include_router(planning_router, prefix="/api/v1")
app.include_router(smartai_router, prefix="/api/v1")
app.include_router(memory_router, prefix="/api/v1")
app.include_router(behavior_router, prefix="/api/v1")
app.include_router(predictions_router, prefix="/api/v1")
app.include_router(feedback_router, prefix="/api/v1")
app.include_router(categorization_router, prefix="/api/v1")
app.include_router(knowledge_router, prefix="/api/v1")
app.include_router(evaluation_router, prefix="/api/v1")
app.include_router(ops_router, prefix="/api/v1")
