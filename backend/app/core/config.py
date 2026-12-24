from functools import lru_cache
from urllib.parse import urlsplit, urlunsplit

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.rls import RLS_APP_ROLE

# B12: únicas origens liberadas por padrão — servem só para desenvolvimento
# local. Ver `validate_cors_configured`.
_DEFAULT_DEV_CORS_ORIGINS = ["http://127.0.0.1:8080", "http://localhost:8080"]


class Settings(BaseSettings):
    # A11: o README manda copiar `.env.example` para `.env` na RAIZ do
    # repositório (onde `docker compose` o lê sozinho, por convenção, para
    # os serviços postgres/redis) e, em seguida, roda o backend de dentro
    # de `backend/` — mas `env_file=".env"` é relativo ao diretório de
    # trabalho ATUAL, então o `.env` da raiz nunca era lido dali, e o
    # backend sempre subia com os defaults de dev. Com dois candidatos, um
    # dos dois sempre resolve para o `.env` de verdade, não importa de
    # onde o processo seja iniciado; o pydantic-settings ignora em
    # silêncio o caminho que não existir.
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    database_url: str = "postgresql+asyncpg://smartbudget:smartbudget@localhost:5432/smartbudget"
    rls_app_password: str = "change-me-rls-app-password"
    redis_url: str = "redis://localhost:6379/0"
    secret_key: str = "change-me-in-production"
    # A9: chaves PRÓPRIAS para cifrar o secret TOTP de MFA (ver
    # app/core/crypto.py), independentes de secret_key — sem isso,
    # rotacionar secret_key por qualquer motivo (ex.: incidente de segurança
    # não relacionado a MFA) tornava todo secret de MFA já cadastrado
    # indecifrável para sempre. Vazia por padrão: crypto.py cai de volta
    # para derivar uma chave de secret_key (compatível com ambientes antigos
    # que nunca configuraram isto). Em produção, gerar com
    # `Fernet.generate_key()` — a PRIMEIRA da lista cifra segredos novos,
    # mas decifrar tenta todas (ver cryptography.fernet.MultiFernet),
    # permitindo rotacionar sem apagão: mantém a chave antiga na lista até
    # todo segredo existente ser re-cifrado com a nova.
    mfa_encryption_keys: list[str] = []
    session_expire_days: int = 30
    # BL-02: sem default. Um ambiente de produção que esqueça de propagar
    # esta variável ao contêiner não deve subir silenciosamente como
    # "development" — isso pularia validate_secrets_configured,
    # validate_cors_configured e validate_email_provider_configured, as
    # três checagens que existem justamente para impedir subir em produção
    # com segredo padrão, CORS de localhost ou sem provedor de e-mail.
    environment: str
    # Fail-safe deliberado: expor o token de reset de senha na resposta da
    # API (ver app/core/email.py) exige esta flag explícita, em vez de
    # depender de `environment != "production"` — um texto livre cujo
    # default já era o lado inseguro. Esquecer de configurar isto em
    # produção continua seguro (default False); só vaza o token se alguém
    # setar True de propósito, o que só deve acontecer em dev local.
    expose_dev_password_reset_token: bool = False
    # B8: provedor transacional de e-mail (ver app/core/email.py) — via SMTP
    # porque é o único protocolo que praticamente todo provedor transacional
    # (SES, Postmark, SendGrid, Mailgun etc.) expõe em comum, sem amarrar o
    # código a um SDK/API específico de um fornecedor. Sem `smtp_host`
    # configurado, nenhum e-mail de verdade pode ser enviado — e
    # `validate_email_provider_configured` (chamado no startup, ver
    # app/main.py) recusa subir fora de `environment=development` sem isto.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_address: str | None = None
    smtp_use_tls: bool = True
    cors_allow_origins: list[str] = _DEFAULT_DEV_CORS_ORIGINS
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:0.5b"
    ollama_request_timeout_seconds: float = 60.0
    bcb_sgs_base_url: str = "https://api.bcb.gov.br/dados/serie/bcdata.sgs"
    bcb_request_timeout_seconds: float = 10.0

    def app_database_url(self) -> str:
        """URL de conexão de runtime: mesmo host/porta/banco de `database_url`,
        mas autenticando como a role restrita por RLS, nunca como a dona das
        tabelas (usada só por migrações)."""
        parts = urlsplit(self.database_url)
        netloc = f"{RLS_APP_ROLE}:{self.rls_app_password}@{parts.hostname}"
        if parts.port:
            netloc += f":{parts.port}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


@lru_cache
def get_settings() -> Settings:
    return Settings()


class InsecureSecretsError(RuntimeError):
    pass


# A11: os mesmos valores de `secret_key`/`rls_app_password` acima — nada
# além desta checagem de startup impedia subir em produção com eles, o
# que equivale a não ter segredo nenhum (qualquer um lendo este arquivo no
# repositório público conhece os dois).
_DEFAULT_SECRET_KEY = "change-me-in-production"
_DEFAULT_RLS_APP_PASSWORD = "change-me-rls-app-password"


def validate_secrets_configured() -> None:
    """Chamado no startup (ver app/main.py), mesmo padrão de
    `validate_email_provider_configured`/`validate_cors_configured`: fora
    de desenvolvimento, recusa subir com os defaults públicos de
    `SECRET_KEY` (assina sessões) ou `RLS_APP_PASSWORD` (credencial da role
    de runtime do banco) — ambos previsíveis por qualquer um que leia o
    código-fonte, então são equivalentes a não ter segredo nenhum."""
    settings = get_settings()
    if settings.environment == "development":
        return
    insecure = []
    if settings.secret_key == _DEFAULT_SECRET_KEY:
        insecure.append("SECRET_KEY")
    if settings.rls_app_password == _DEFAULT_RLS_APP_PASSWORD:
        insecure.append("RLS_APP_PASSWORD")
    if insecure:
        raise InsecureSecretsError(
            f"{', '.join(insecure)} ainda está com o valor padrão (de desenvolvimento) fora de "
            "environment=development — configure um segredo real antes de subir em produção."
        )


class CorsNotConfiguredError(RuntimeError):
    pass


def validate_cors_configured() -> None:
    """Chamado no startup (ver app/main.py), espelhando
    `validate_email_provider_configured`: fora de desenvolvimento, recusa
    subir se `CORS_ALLOW_ORIGINS` ainda for só o default de dev
    (127.0.0.1/localhost) — os três apps publicados (B12) passam a apontar
    para uma API de produção via `SMARTBUDGET_API_URL`, e essa API bloquearia
    o próprio frontend publicado se a origem real dele nunca tiver sido
    adicionada aqui."""
    settings = get_settings()
    if settings.environment == "development":
        return
    if settings.cors_allow_origins == _DEFAULT_DEV_CORS_ORIGINS:
        raise CorsNotConfiguredError(
            "CORS_ALLOW_ORIGINS precisa incluir a origem real do frontend publicado fora de "
            "environment=development — os defaults de desenvolvimento (127.0.0.1/localhost) "
            "bloqueariam o próprio frontend publicado de chamar esta API."
        )
