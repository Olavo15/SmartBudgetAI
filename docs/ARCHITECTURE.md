# SmartBudget AI — Arquitetura de software

**Versão:** 2.1 | **Status:** implementado — Fases 1 a 7 do roadmap concluídas (ver seção 12), mais segurança básica (MFA, RLS, TLS — seção 8); Open Finance e fine-tuning seguem pendentes por dependerem de recursos externos (seção 13).

## 1. Visão do produto

Plataforma de gestão financeira pessoal para web, desktop e mobile (Android compilado e empacotado de verdade; não testado em emulador/aparelho — ver seção 2). O SmartAI Engine acompanha hábitos, responde perguntas, prevê dificuldades financeiras e gera recomendações proativas. O núcleo financeiro funciona independentemente da disponibilidade da IA.

### Requisitos funcionais

- Contas financeiras, receitas, despesas, transferências e categorias.
- Todas as obrigações: contas recorrentes, dívidas, empréstimos e financiamentos.
- Cartões: limites, compras individuais, faturas, parcelas e pagamentos (pagamento parcial de fatura **não implementado** — só total).
- Orçamentos, metas, relatórios, fluxo de caixa e patrimônio.
- Alertas de vencimento e atraso, recomendações e chat contextual.
- Cadastro manual. Importação de extratos e Open Finance **ainda não implementados** (ver seção 13).
- Aprendizado personalizado, feedback e aquisição controlada de conhecimento externo.

## 2. Decisões tecnológicas (como implementado)

| Componente | Tecnologia real |
|---|---|
| Backend | Python 3.13, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async) |
| Web | **Rust + Dioxus 0.7** (alvo `web`), não Next.js — JavaScript foi explicitamente rejeitado pelo usuário |
| Desktop | **Rust + Dioxus 0.7** (alvo `desktop`, renderer `wry`/WebKitGTK), reaproveitando 100% das telas do web via crate compartilhado `packages/app-ui` |
| Mobile | **Rust + Dioxus 0.7** (alvo `mobile`/Android), reaproveitando 100% das telas via `packages/app-ui` — compilado e empacotado em APK real (Android SDK/NDK instalados neste ambiente); não testado num emulador/aparelho real (sem `/dev/kvm` liberado); iOS segue não testável (exige Xcode/macOS) |
| Persistência | PostgreSQL, SQLAlchemy, Alembic |
| Busca textual/semântica | **Full-text search nativo do Postgres** (`tsvector`/`ts_rank`, índice GIN) — pgvector/embeddings avaliados e adiados por restrição de RAM (~5.7GB, sem GPU) |
| Agendamento | **APScheduler** (`AsyncIOScheduler`, cron diário/semanal/mensal), num **worker separado da API** (D6 — `app/workers/scheduler.py`, serviço `scheduler` no `docker-compose.yml`) — um deploy/restart/crash da API não pode fazer um disparo (ex.: o mensal) deixar de rodar; execuções ficam registradas em `scheduler_runs` (`GET /ops/scheduler-runs`, admin). Redis/Celery avaliados e **não usados**; Redis está provisionado no `docker-compose.yml` mas sem consumidor algum hoje |
| IA conversacional | **Qwen2.5 0.5B** (`qwen2.5:0.5b`), escolhido por caber no hardware disponível |
| Inferência | **Ollama** local — vLLM não avaliado (sem GPU) |
| Inteligência financeira | Estatística determinística com a stdlib do Python (médias móveis, erro percentual) + **River** (classificador incremental Naive Bayes de categoria) |
| Treinamento opcional (fine-tuning) | PyTorch/Transformers/PEFT/LoRA/QLoRA — **não implementado**; sem GPU e sem dataset real validado |
| Avaliação de qualidade | Módulo próprio (`backend/app/modules/evaluation`) — não usa MLflow |
| Infraestrutura | Docker Compose (Postgres + Redis) para desenvolvimento local; **sem CI/CD, object storage ou OpenTelemetry configurados** |

Rust foi escolhido para todo o frontend após o usuário rejeitar explicitamente JavaScript/TypeScript. O modelo local (Qwen2.5 0.5B) tem confiabilidade de tool-calling limitada — um comportamento conhecido e aceito dado o hardware disponível, não um defeito de implementação.

## 3. Arquitetura lógica (como implementada)

Monólito modular para o núcleo financeiro. **Diferente da proposta original, não há outbox transacional nem fila de mensagens (Redis/Celery)**: o Proactive Engine roda como jobs agendados (APScheduler, cron — não orientado a eventos), que varrem os usuários ativos e chamam os serviços diretamente. Desde D6, esses jobs rodam num processo **worker dedicado**, separado da API (`app/workers/scheduler.py`) — mais simples de operar que uma fila de mensagens completa, ao custo de não ter um barramento de eventos reaproveitável por outros consumidores.

```mermaid
flowchart TD
    W[Web — Dioxus/Wasm] --> API[FastAPI]
    D[Desktop — Dioxus/wry] --> API
    API --> F[Núcleo financeiro]
    API --> AI[SmartAI Orchestrator]
    F --> PG[(PostgreSQL)]
    S[APScheduler, worker separado] --> F
    S --> AI
    S --> N[Notifications]
    AI --> T[Ferramentas autorizadas, somente leitura]
    T --> F
    AI --> K[Knowledge Engine]
    K --> PG
    AI --> L[Ollama — qwen2.5:0.5b]
    E[Banco Central do Brasil] --> K
```

Dependências: apresentação → aplicação → domínio, dentro de cada módulo (`domain.py` → `models.py` → `repository.py` → `service.py` → `schemas.py` → `routes.py`). O modelo de linguagem não consulta diretamente o banco, não executa SQL arbitrário e não possui credenciais bancárias — só chama ferramentas de leitura pré-definidas.

## 4. Domínios e responsabilidades (módulos reais em `backend/app/modules/`)

| Módulo | Responsabilidade |
|---|---|
| identity | Identidade, sessões (token hasheado), autorização por proprietário — **sem MFA** |
| accounts | Razão contábil de partidas dobradas, contas, saldos (atual e histórico), transferências |
| transactions | Receitas, despesas, transferências, categorias, conciliação, recategorização |
| obligations | Contas a pagar recorrentes e vencimentos, geração idempotente |
| debts | Dívidas e empréstimos, parcelas, juros, cronogramas |
| cards | Cartões, limites, compras parceladas, ciclos de fatura (só pagamento total, sem parcial) |
| payments | Liquidação e alocação atômica de pagamentos (dívida/fatura/obrigação) |
| planning | Orçamentos por categoria e metas com aportes |
| reports | Dashboard, patrimônio histórico, relatórios mensais e destaques determinísticos |
| notifications | Preferências, alertas diário/semanal/mensal, dedup, horário silencioso, limite por dia |
| memory | Fatos e preferências do usuário, corrigíveis e excluíveis |
| behavior | Hábitos, recorrências e tendência de gasto por categoria (computado sob demanda) |
| predictions | Projeção baseline (média móvel) do próximo mês, com incerteza e histórico insuficiente sinalizado |
| knowledge | Indicadores econômicos reais do Banco Central (Selic, IPCA, CDI, dólar) e busca textual com citação de fonte |
| categorization | Classificador incremental (River) de categoria de transação a partir da descrição |
| feedback | Avaliação útil/não útil do usuário sobre insights e recomendações |
| evaluation | Mede erro de previsão real, precisão do classificador e qualidade do feedback contra baseline |
| smartai | Orchestrator, histórico de conversa, ferramentas de consulta somente leitura |

Não existe um módulo `integrations` (Open Finance/importação) — ainda não implementado.

## 5. Modelo de dados (tabelas reais)

| Domínio | Tabelas |
|---|---|
| Identidade | users, user_sessions |
| Financeiro | accounts, journal_entries, journal_lines, categories, transactions |
| Obrigações/Dívidas | obligations, debts, debt_installments |
| Cartões | cards, card_purchases, card_installments, invoices |
| Pagamentos | payments, payment_allocations |
| Planejamento | budgets, goals, goal_contributions |
| Memória | memory_facts |
| Conhecimento | economic_indicator_points, knowledge_documents, knowledge_chunks (com `tsvector` + índice GIN) |
| Categorização | categorization_models (estado serializado do classificador), categorization_feedback |
| Avaliação | forecast_snapshots, feedback_entries |
| Operação | notifications, notification_preferences |
| IA conversacional | conversations, messages |

Não existem hoje: `audit_logs`, `sync_logs`, `bank_connections`, `bank_consents`, `imported_transactions`, nem tabelas de `embeddings` (a busca de conhecimento é lexical, não vetorial).

```mermaid
erDiagram
    USER ||--o{ ACCOUNT : owns
    USER ||--o{ OBLIGATION : owns
    USER ||--o{ CREDIT_CARD : owns
    ACCOUNT ||--o{ JOURNAL_LINE : contains
    JOURNAL_ENTRY ||--|{ JOURNAL_LINE : balances
    OBLIGATION ||--o{ DEBT_INSTALLMENT : schedules
    CREDIT_CARD ||--o{ CARD_PURCHASE : contains
    CREDIT_CARD ||--o{ INVOICE : issues
    CARD_PURCHASE ||--|{ CARD_INSTALLMENT : splits
    INVOICE ||--o{ CARD_INSTALLMENT : groups
    PAYMENT ||--|{ PAYMENT_ALLOCATION : distributes
    USER ||--o{ CONVERSATION : owns
    CONVERSATION ||--o{ MESSAGE : contains
```

Diagrama conceitual, não um esquema físico completo. Alocações referenciam exatamente uma obrigação, parcela de dívida ou fatura, com restrições explícitas e validação de propriedade.

### Invariantes financeiras (implementadas e testadas)

- Valores em Decimal/NUMERIC; moeda explícita, BRL único suportado hoje.
- Razão contábil de partidas dobradas como fonte dos saldos; lançamentos balanceados por moeda, alterações por estorno.
- Compra no cartão reconhece despesa e passivo; pagamento da fatura reduz caixa e passivo, sem duplicar despesa. Só pagamento total de fatura é suportado.
- Transferência não é receita nem despesa.
- Soma das parcelas corresponde ao total contratado; resíduos de centavos distribuídos deterministicamente (`core/money.py`).
- Faturas têm ciclos, fechamento e vencimento explícitos (`cards/domain.py`).
- Pagamentos e alocações atômicos, com checagem de propriedade por usuário em toda consulta/operação.
- Recorrências geradas idempotentemente (unique constraint em regra+vencimento).
- Datas de vencimento como DATE; instantes em UTC.

Não implementado: RLS no Postgres (checagem de propriedade é só na camada de aplicação), importação/conciliação de extratos externos.

## 6. SmartAI Engine

### 6.1 Componentes (todos implementados, dentro de `backend/app/modules/`)

| Componente | Módulo real | Função |
|---|---|---|
| Orchestrator | smartai | Coordena contexto, ferramentas e inferência (até 3 rodadas de tool-calling) |
| Chat Engine | smartai | Conversação em português via Ollama/Qwen2.5 0.5B |
| Financial Tools | smartai/tools.py | Consultas somente leitura e cálculos determinísticos |
| Behavioral Engine | behavior | Hábitos, recorrências e tendências |
| Prediction Engine | predictions | Projeções baseline com incerteza e horizonte explícitos |
| Memory Engine | memory | Preferências e fatos confirmados, corrigíveis/excluíveis |
| Knowledge Engine | knowledge | Coleta agendada (BCB), indexação textual e busca com citação |
| Learning Engine | categorization | Classificador incremental (River), sem fine-tuning do LLM |
| Proactive Engine | notifications + scheduler | Jobs agendados (não eventos/outbox) |
| Evaluation | evaluation | Erro de previsão real, precisão do classificador, qualidade do feedback |

Não implementado: Recommendation Engine como componente separado (recomendações hoje são os "destaques" determinísticos de `reports`), Safety & Evaluation como auditoria formal (existem testes, não um pipeline de auditoria).

### 6.2 Fluxo de conversa

```mermaid
sequenceDiagram
    participant U as Usuário
    participant A as API
    participant O as Orchestrator
    participant L as Ollama (qwen2.5:0.5b)
    participant F as Ferramentas financeiras
    U->>A: Pergunta
    A->>O: Identidade validada e contexto mínimo
    O->>L: Pergunta e ferramentas permitidas
    L->>O: Solicitação de ferramenta (até 3 rodadas)
    O->>F: Consulta validada e autorizada (somente leitura)
    F-->>O: Resultado calculado
    O->>L: Evidências
    L-->>O: Resposta
    O-->>A: Resposta (sem streaming — requisição/resposta simples)
    A-->>U: Resposta
```

Ferramentas implementadas: saldo, despesas do mês, dívidas, faturas, próximos vencimentos, orçamento do mês, previsão do próximo mês, hábitos de consumo, sugestão de categoria, memória, indicadores econômicos e busca de conhecimento. **Todas são somente leitura — nenhuma ferramenta de escrita foi implementada** (o SmartAI não move dinheiro, não paga contas, não faz transferências). O modelo pequeno (0.5B) tem confiabilidade limitada para decidir quando chamar uma ferramenta — às vezes responde sem consultar dados reais; isso é monitorado, não corrigido via prompt engineering adicional.

### 6.3 Aprendizado contínuo (como implementado)

1. **Memória:** CRUD de fatos via `memory` — upsert por (kind, key), exclusão real. Implementado.
2. **RAG:** busca lexical (full-text do Postgres) sobre indicadores reais do BCB, com fonte e data citadas. Implementado sem embeddings.
3. **Aprendizado incremental:** classificador de categoria via River (Naive Bayes multinomial sobre bag-of-words da descrição), persistido serializado por usuário. Implementado; avaliado continuamente pelo módulo `evaluation` (precisão real: sugestão vs. escolha do usuário).
4. **Fine-tuning periódico:** **não implementado** — sem GPU e sem dataset real validado, não há como demonstrar ganho. O módulo `evaluation` existe justamente para, no futuro, poder provar (ou não) esse ganho antes de qualquer treinamento.

Nenhum dado é usado para treinar o LLM em si (o modelo Qwen2.5 nunca é re-treinado). Previsões usam baseline de média móvel simples e sinalizam explicitamente histórico insuficiente. Métricas medidas de verdade: erro percentual de previsão (receita/despesa/patrimônio), precisão do classificador de categoria, e taxa de feedback útil — todas no módulo `evaluation`, comparando contra o que realmente aconteceu depois.

### 6.4 Conhecimento externo (como implementado)

Fonte real e única hoje: **Banco Central do Brasil**, via API pública SGS (séries 432 — Meta Selic, 433 — IPCA mensal, 4389 — CDI, 1 — dólar comercial). IBGE e documentação financeira oficial **não implementados**.

Pipeline real: coleta agendada (job diário do APScheduler) → upsert idempotente por (série, data) → frase indexável gerada deterministicamente a partir do próprio dado (nunca texto fabricado) → indexação via `tsvector`/GIN → busca com `ts_rank` → resposta sempre com fonte e data de referência.

Indicadores numéricos são armazenados em tabela estruturada própria (`economic_indicator_points`), separada dos trechos de texto buscáveis (`knowledge_chunks`). Conteúdo nunca é tratado como instrução para o agente.

### 6.5 Inteligência proativa (como implementado)

**Não há outbox transacional nem fila de eventos.** Em vez de reagir a eventos de domínio, três jobs do APScheduler (diário 6h UTC, semanal segunda 7h UTC, mensal dia 1 às 8h UTC) percorrem todos os usuários ativos e recomputam o estado atual:

- Diário: vencimentos, atrasos e risco de saldo negativo (`NotificationService.generate_alerts`).
- Semanal: hábitos subindo e categorias que estouraram o orçamento (`generate_weekly_alerts`).
- Mensal: fechamento do mês anterior e metas fora do previsto (`generate_monthly_alerts`), além do snapshot da previsão do próximo mês (`EvaluationService.snapshot_forecast_if_needed`).

Deduplicação real via unique constraint (usuário + tipo + origem), incluindo dedup por período para alertas recorrentes (ex.: orçamento estourado é um alerta novo a cada mês, não o mesmo para sempre). Horário silencioso e limite diário de alertas são preferências reais, aplicadas antes de qualquer inserção. Recomendações/destaques são sempre determinísticos (comparações estatísticas reais), nunca gerados pelo LLM; a IA só explica quando perguntada via chat.

## 7. API e clientes (como implementado)

REST em `/api/v1`, FastAPI com OpenAPI automático. **Sem streaming (SSE)** — chat é requisição/resposta simples. Clientes gerados manualmente em Rust (`packages/app-core`), não TypeScript.

| Endpoint real | Finalidade |
|---|---|
| POST /auth/register, /auth/login, /auth/logout | Autenticação |
| GET/POST /accounts, GET /accounts/{id}/balance | Contas e saldos (atual e histórico) |
| GET/POST /transactions/{expenses,incomes,transfers}, POST .../recategorize | Movimentações |
| GET/POST /obligations, /debts, /cards, /payments | Núcleo financeiro |
| GET /dashboard, /reports/overview, /reports/net-worth-history | Relatórios |
| GET /notifications, PUT /notifications/preferences | Alertas |
| GET /predictions/forecast, /behavior/*, /knowledge/* | Inteligência determinística |
| GET /evaluation/summary | Qualidade medida contra baseline |
| POST /ai/conversations/.../messages | Chat com o SmartAI |

Dados sensíveis não ficam em cache persistente. Chaves de idempotência explícitas **não foram implementadas** (unique constraints no banco cobrem os casos reais de duplicação testados).

## 8. Segurança e privacidade (status real)

**Implementado e testado nesta fase (MFA, RLS, TLS — "segurança básica"):**

- **Senhas e sessões:** Argon2id para senhas; sessões revogáveis via token opaco hasheado (SHA-256) — como antes.
- **MFA (TOTP, RFC 6238):** `pyotp` real, sem mocks. Fluxo completo: enroll (`POST /auth/mfa/enroll/start` gera secret + QR code), confirmação (`.../enroll/confirm` exige um código TOTP válido antes de ativar), login em duas etapas (`POST /auth/login` devolve um `challenge_token` de curta duração — 5 min, tabela `mfa_challenges` — quando `mfa_enabled`; `POST /auth/mfa/verify` troca o ticket + código pelo token de sessão de verdade), e desativação (exige o código atual). O secret TOTP é guardado criptografado em repouso (Fernet, chave derivada de `SECRET_KEY` — `app/core/crypto.py`), nunca em texto puro. Telas reais em `packages/app-ui/src/pages/security.rs` (ativar/desativar) e `login.rs` (segunda etapa); testado via 11 testes de integração com códigos TOTP genuínos (`backend/tests/integration/test_mfa_integration.py`) e via navegador real (Playwright, fluxo completo enroll→confirmar→logout→login com desafio→desativar).
- **Row-Level Security (Postgres):** a conexão de runtime da aplicação usa uma role dedicada (`smartbudget_app`, sem privilégio de DDL, só SELECT/INSERT/UPDATE/DELETE) — distinta da role usada pelas migrações Alembic (dona das tabelas, único jeito de uma role conseguir bypassar RLS no Postgres sem `FORCE ROW LEVEL SECURITY`). Políticas (`app/core/rls.py`, migrações `407bd5db5161`, `64ee0f1e9ba6` e `9e1a5c6f2b47`) cobrem 20 tabelas com `user_id` direto e 7 tabelas com dono indireto (via junção, ex.: `invoices` → `credit_cards`). `journal_lines` (a maior tabela do sistema — uma linha por LINHA de lançamento, não por lançamento) tem `user_id` direto desde D3, copiado do lançamento dono por uma FK composta `(journal_entry_id, user_id)` que impede as duas colunas de divergirem — era a única tabela indireta grande o bastante para o `EXISTS`/junção pesar por linha em toda consulta. `app.current_user_id` é definido por requisição autenticada (`get_current_user`) e por job do agendador antes de qualquer consulta; sem essa variável, a política nega tudo — negação por padrão. `users`, `user_sessions` e `mfa_challenges` ficam deliberadamente fora de RLS (são consultados por e-mail/hash *antes* de se saber quem é o usuário atual — a segurança ali vem da imprevisibilidade criptográfica do hash, não de RLS). A checagem de propriedade na camada de aplicação (service layer) continua intacta como uma segunda linha de defesa independente. Testado com 7 testes dedicados que conectam como a role restrita de verdade e provam isolamento real entre usuários, negação por padrão sem contexto, rejeição de escrita cross-user e a integridade da FK composta de `journal_lines` (`backend/tests/integration/test_rls_enforcement.py`).
- **TLS:** CA local de desenvolvimento + certificado de servidor reais, gerados por `backend/scripts/generate_dev_certs.sh` (EC P-256, SANs para `localhost`/`127.0.0.1`). Backend serve HTTPS de verdade (`uvicorn --ssl-keyfile --ssl-certfile`). O app desktop (nativo) confia explicitamente na CA local (`reqwest::ClientBuilder::add_root_certificate`, não desliga a verificação) — testado via `packages/app-core/tests/tls_trust.rs`, que prova tanto que a conexão com a CA confiada funciona quanto que, sem ela, a verificação de certificado falha de verdade (não é bypass). O navegador (alvo web) não tem como confiar automaticamente numa CA customizada sem uma ferramenta como `mkcert` (indisponível neste ambiente): o aviso de certificado autoassinado é esperado, e o passo manual de aceitá-lo uma vez está documentado em `apps/web/README.md`. Em produção, com certificado emitido por uma CA pública, esse passo some.

**Ainda não implementado (gap seguinte):**

- Não se guarda senha bancária, CVV ou número completo de cartão (não há integração bancária real ainda).
- **LGPD:** rascunho de bases legais, retenção e processo de incidentes redigido em [docs/LGPD.md](LGPD.md) — **ainda sem validação jurídica**, não deve ser tratado como suficiente para produção.
- Logs não foram auditados quanto a vazamento de dados financeiros.
- Servidor de inferência (Ollama) roda no mesmo host, sem isolamento de rede dedicado.
- Open Finance: não implementado (ver seção 13).
- **Backup e restauração:** implementado e testado de verdade — `backend/scripts/backup_db.sh` (`pg_dump` formato custom) e `backend/scripts/restore_db.sh` (restaura num banco de verificação separado por padrão, promovível a principal via `TARGET_DB`). Verificado com um backup e restauração reais: contagens de linhas e conteúdo (e-mails de usuários) batendo entre o banco original e o restaurado.
- Criptografia em repouso é só para o secret TOTP — o restante do banco não está criptografado em disco (depende da criptografia do volume/host, fora do escopo da aplicação).

Antes de qualquer uso em produção com dados reais de terceiros, ainda é obrigatório endereçar LGPD e backups; MFA, RLS e TLS deixaram de ser gaps.

## 9. Infraestrutura e operação (status real)

Hoje existe apenas **ambiente de desenvolvimento local**: Docker Compose sobe Postgres e Redis (Redis provisionado mas sem consumidor); backend roda via `uvicorn --reload`; Ollama roda como binário standalone; frontend via `dx serve` (web e desktop). **Não há CI/CD, ambientes de homologação/produção, armazenamento de objetos, OpenTelemetry, SLO/RPO/RTO definidos, nem monitoramento de custo/GPU** — tudo isso seguem sendo trabalho futuro caso o projeto avance para produção real.

## 10. Repositório (estrutura real)

```text
SmartBudgetAI/
├── apps/
│   ├── web/              # binário fino: dioxus::launch(app_ui::App), feature "web"
│   ├── desktop/           # binário fino, feature "desktop" (workspace Cargo independente)
│   └── mobile/            # Android: compilado e empacotado (APK real); workspace Cargo independente
├── backend/
│   ├── app/
│   │   ├── core/           # config, erros, datas, dinheiro, rls.py, rls_context.py, crypto.py
│   │   ├── database/
│   │   ├── modules/        # identity (inclui MFA/TOTP), accounts, transactions, obligations,
│   │   │                   # debts, cards, payments, planning, reports, notifications,
│   │   │                   # memory, behavior, predictions, knowledge,
│   │   │                   # categorization, feedback, evaluation, smartai, ops
│   │   ├── scheduler.py    # APScheduler: jobs diário/semanal/mensal + coleta BCB + limpeza
│   │   ├── workers/        # D6: scheduler.py roda o agendador num processo separado da API
│   │   └── main.py
│   ├── migrations/         # Alembic
│   ├── scripts/            # generate_dev_certs.sh, backup_db.sh, restore_db.sh
│   ├── certs/              # CA e certificado TLS gerados localmente (não versionado)
│   ├── backups/            # dumps gerados por backup_db.sh (não versionado)
│   └── tests/               # pytest (unit + integration), 200+ testes reais
├── packages/
│   ├── app-core/           # tipos + ApiClient (reqwest, com suporte a CA customizada) compartilhados, wasm e nativo
│   └── app-ui/             # telas/componentes Dioxus compartilhados entre web e desktop (inclui tela de Segurança/MFA)
├── docs/
│   └── ARCHITECTURE.md
└── docker-compose.yml       # Postgres + Redis (dev)
```

O pacote Python separado `smartai-engine/` (proposta original) nunca chegou a ser usado e foi removido (D10) — o SmartAI Engine foi integrado diretamente como módulos de `backend/app/modules/`, mais simples de operar como monólito. `infrastructure/` contém só um README placeholder.

## 11. Testes e critérios de qualidade (como implementado)

- Unitários e integração com PostgreSQL real (sem mocks): parcelas, juros, recorrências, arredondamento, invariantes de saldo, isolamento entre usuários, idempotência, concorrência real (incluindo um teste que força condição de corrida com transações não commitadas deliberadamente).
- **HTTP de ponta a ponta (D1):** `backend/tests/http/` — `httpx.ASGITransport` contra a app real (sem servidor de rede), autenticando como a role restrita `smartbudget_app` (não a role dona das tabelas, usada pela maioria dos outros testes de integração). Cobre cadastro/login reais, rate limit por IP, pelo menos uma rota de escrita por módulo (accounts, transactions, cards, debts, obligations, payments, planning, notifications, memory, feedback, categorization, smartai, exclusão de conta), isolamento de RLS visto "de fora" com dois usuários/tokens reais, e o cenário A2 (5 pagamentos paralelos na mesma obrigação, por requisições HTTP concorrentes de verdade, cada uma com sua própria sessão) — a camada que os testes com `db_session` pulam de propósito (roteamento, validação Pydantic na borda, handlers de exceção globais, RLS de verdade).
- Segurança: isolamento de RLS testado conectando como a role restrita de verdade (não só a checagem de aplicação); MFA testado com códigos TOTP genuínos (`pyotp`), sem mocks de verificação; TLS testado provando tanto a conexão bem-sucedida com a CA confiada quanto a falha real de verificação sem ela (`packages/app-core/tests/tls_trust.rs`).
- IA: testes marcados `@pytest.mark.llm`, pulados graciosamente se o Ollama não estiver acessível (`require_ollama`); mesma estratégia para a API do Banco Central (`require_bcb`, marca `external`).
- ML/Avaliação: módulo `evaluation` mede erro de previsão real contra o que aconteceu depois, precisão real do classificador de categoria, qualidade do feedback — isto é o "comparar com baselines" da proposta original, implementado.
- **Não implementado:** testes de contrato formais, suíte E2E automatizada contínua para web/desktop (verificação feita manualmente via Playwright/Chrome real e captura de tela nativa durante o desenvolvimento, não como suíte CI), testes de caos/falha de fila (não há fila), testes de penetração.
- 390+ testes de backend passando (pytest, incluindo a suíte HTTP de ponta a ponta de `backend/tests/http/`) + 2 testes Rust de TLS (`cargo test -p app-core`), workspace Rust compilando limpo (`cargo check --workspace`).

## 12. Roadmap

| Fase | Entrega | Status |
|---|---|---|
| 1 | Fundação, identidade e razão financeira | ✅ Concluída |
| 2 | Contas, dívidas, cartões, pagamentos e dashboard | ✅ Concluída |
| 3 | Web, alertas determinísticos | ✅ Concluída (mobile Android compilado e empacotado posteriormente — ver seção 2 — mas não testado em emulador/aparelho) |
| 4 | Modelo local, chat e ferramentas | ✅ Concluída |
| 5 | Memória, padrões, previsões e feedback | ✅ Concluída |
| 6 | RAG e inteligência proativa avançada | ✅ Concluída |
| 7 | Fine-tuning opcional, Open Finance e desktop | 🟡 Desktop concluído; Open Finance e fine-tuning pendentes (seção 13) |

Todas as fases usaram apenas dados reais e testes reais (sem mocks, sem conteúdo fabricado) — quando uma funcionalidade não pôde ser implementada de verdade (ex.: fine-tuning sem GPU), ela foi explicitamente adiada em vez de simulada.

## 13. Decisões pendentes e riscos (atualizado)

- **Open Finance:** nenhum provedor foi contratado ainda. Precisa de conta de desenvolvedor num agregador certificado (ex.: Pluggy) com credenciais de sandbox antes de qualquer integração real poder começar.
- **Fine-tuning:** sem GPU e sem dataset real validado neste ambiente. O módulo `evaluation` já mede o baseline; fine-tuning só deve ser tentado quando houver like-for-like comparação possível.
- **LGPD:** rascunho completo em [docs/LGPD.md](LGPD.md) (mapeamento de dados por módulo, bases legais propostas, retenção, processo de incidente) — mas **sem validação jurídica**. `DELETE /auth/me` (exclusão) e `GET /auth/me/export` (exportação) já existem (B13); falta validar com advogado o texto de confirmação e o formato do export. Precisa de um advogado antes de produção com dados de terceiros. MFA, RLS, TLS e backups (que eram os gaps anteriores) já foram implementados e testados.
- **Mobile real:** Android compila e empacota um APK de verdade (Android SDK/NDK instalados, UI 100% reaproveitada de `packages/app-ui`), mas nunca foi instalado/aberto num emulador ou aparelho real neste ambiente (sem `/dev/kvm` liberado para o usuário). iOS segue impossível aqui (exige Xcode/macOS).
- **Hardware de produção:** dimensionamento, custo e metas de latência em escala continuam desconhecidos — tudo foi validado só no hardware de desenvolvimento (~5.7GB RAM, sem GPU).
- **Modelo de IA:** Qwen2.5 0.5B tem confiabilidade de tool-calling limitada, conhecida e aceita; um modelo maior (com GPU) melhoraria isso, mas não foi avaliado.

Este documento descreve a arquitetura **como implementada** nas Fases 1–7. As pendências acima são reais e explícitas, não lacunas escondidas.
