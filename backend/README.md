# backend

API do SmartBudget AI, em FastAPI, com SQLAlchemy assíncrono e PostgreSQL. Inclui as regras financeiras, o motor de IA e os jobs agendados.

Requer Python 3.12 ou superior e Docker, para o Postgres e o Redis.

## Rodando

O passo a passo está no [README da raiz](../README.md#backend). Com o ambiente configurado:

```bash
cd backend
source .venv/bin/activate
alembic upgrade head
uvicorn app.main:app --reload --port 8010 --ssl-keyfile certs/server.key --ssl-certfile certs/server.crt
```

- Documentação interativa: `https://127.0.0.1:8010/docs`
- Verificação de saúde: `https://127.0.0.1:8010/health`

## Estrutura

| Caminho | Conteúdo |
|---|---|
| `app/main.py` | Aplicação, tratamento de erros e registro das rotas |
| `app/scheduler.py` | Jobs agendados |
| `app/core/` | Configuração, criptografia, dinheiro, datas, e-mail, rate limit e RLS |
| `app/database/` | Base dos modelos e sessões do banco |
| `app/modules/` | Módulos de negócio |
| `migrations/` | Migrações do Alembic |
| `scripts/` | Certificados de desenvolvimento, backup e restauração |
| `tests/` | Testes unitários e de integração |

### Módulos

| Área | Módulos |
|---|---|
| Usuários | `identity` (login, sessões, MFA, exportação e exclusão da conta) |
| Finanças | `accounts`, `transactions`, `obligations`, `debts`, `cards`, `payments`, `planning`, `reports` |
| Inteligência | `smartai`, `memory`, `behavior`, `predictions`, `knowledge`, `categorization`, `feedback`, `evaluation` |
| Alertas | `notifications` |

Os módulos seguem as mesmas camadas, conforme a necessidade de cada um: `routes.py` → `service.py` → `repository.py` → `models.py`, com regras puras em `domain.py` e contratos da API em `schemas.py`.

## Configuração

As variáveis são lidas de `backend/.env` e do `.env` da raiz; se a mesma variável estiver nos dois, vale a da raiz. A lista completa, com os valores padrão, está em `app/core/config.py`.

| Variável | Uso |
|---|---|
| `DATABASE_URL` | Conexão da role dona das tabelas, usada nas migrações |
| `RLS_APP_PASSWORD` | Senha da role restrita `smartbudget_app`, usada pela API |
| `REDIS_URL` | Redis, usado no rate limit |
| `SECRET_KEY` | Segredo da aplicação |
| `MFA_ENCRYPTION_KEYS` | Chaves Fernet dos segredos de MFA, em lista JSON; sem elas, a chave é derivada de `SECRET_KEY` |
| `CORS_ALLOW_ORIGINS` | Origens permitidas, em lista JSON |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_ADDRESS` | Envio de e-mails |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Modelo de linguagem do chat |

Defina `RLS_APP_PASSWORD` antes da primeira migração, porque é ela que cria a role com essa senha.

Com `ENVIRONMENT` diferente de `development`, a API não inicia se faltar o SMTP, se `CORS_ALLOW_ORIGINS` estiver no valor padrão ou se `SECRET_KEY` ou `RLS_APP_PASSWORD` ainda forem os de exemplo.

## Jobs agendados

Rodam dentro do processo da API, em horário UTC. Um lock no Postgres evita execução duplicada quando há mais de uma réplica.

| Job | Quando |
|---|---|
| Coleta de indicadores do Banco Central | Todo dia, 5h |
| Alertas diários e contas recorrentes | Todo dia, 6h |
| Alertas semanais | Segunda-feira, 7h |
| Alertas mensais e registro da previsão | Dia 1, 8h |

## Testes

Os testes de integração usam Postgres e Redis reais. Crie o banco de teste uma vez, a partir da raiz do repositório:

```bash
docker compose exec postgres createdb -U smartbudget smartbudget_test
```

Depois, em `backend/`:

```bash
pytest               # tudo
pytest tests/unit    # só os unitários
```

As tabelas de `smartbudget_test` são apagadas e recriadas durante os testes. Os testes que dependem do Ollama ou da API do Banco Central são pulados quando o serviço não está disponível.

## Backup e restauração

Ver o [README da raiz](../README.md#backup-e-restauração-do-banco).
