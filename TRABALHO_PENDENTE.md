# O que falta de RELATORIO_SENIOR.md

Estado desta sessão: todos os **16 Bloqueadores de Lançamento (B1-B16)** e **17 dos 20 Riscos Altos (A1-A20)** foram corrigidos, testados (incluindo testes de concorrência com conexões reais e, em alguns casos, verificação ponta-a-ponta contra o Postgres/Redis de verdade) e a suíte completa do backend está verde (339 passed, 2 skipped — os 2 skips são testes que dependem de um Ollama local, fora deste ambiente). O frontend (`app-core`/`app-ui`) compila limpo.

## Riscos Altos ainda pendentes (3 de 20)

### A14 — SmartAI perde a pergunta quando o modelo demora
**Onde:** `packages/app-core/src/api.rs:10,132`; `backend/app/core/config.py:29`; `backend/app/database/session.py:12-18`; `backend/app/modules/smartai/orchestrator.py:29-60`; `backend/app/modules/smartai/service.py:46-55`; `backend/app/modules/smartai/tools.py:413-423`

O timeout do cliente (15s) é bem menor que o pior caso do servidor (até 240s, 4 chamadas de 60s ao modelo). A transação do banco fica aberta durante toda a inferência — com 40 conexões no pool, 40 conversas lentas travam a API inteira. `execute_tool` não usa `SAVEPOINT`, então uma falha de uma ferramenta quebra a gravação seguinte, e o texto da exceção vaza para o modelo.

**Correção prevista:** gravar a mensagem do usuário e fazer `commit()` ANTES de chamar o modelo (chamando `set_rls_user` de novo na transação seguinte, já que ela fecha). Responder por streaming ou devolver 202 com consulta posterior em vez de seassionar a conexão HTTP inteira. Usar `begin_nested()` (SAVEPOINT) em cada chamada de ferramenta. Limitar o histórico enviado ao modelo às últimas 20 mensagens, 2000 caracteres cada.

### A16 — Consultas N+1 nas telas mais acessadas
**Onde:** `backend/app/modules/reports/service.py:131-138,208-213,230-231,248-269`; `backend/app/modules/behavior/service.py:53-63`; `backend/app/modules/predictions/service.py:37-38`; `backend/app/modules/planning/service.py:83-87`; `backend/app/modules/cards/service.py:282-283`; `backend/app/modules/smartai/tools.py:47-50,72-75,85-86,104-108`; `backend/app/modules/notifications/routes.py:29-31`; `packages/app-ui/src/pages/accounts.rs:157-160`

Painel: cartões × faturas × 3 consultas. Contas: meses × contas × 2 no backend, mais uma chamada HTTP por conta no frontend. `GET /notifications` roda os três níveis de alerta a cada abertura de tela.

**Correção prevista:** agregar com `GROUP BY date_trunc('month', occurred_on), category_id` numa única consulta; reutilizar `list_pending_invoices_for_user` em vez de reconsultar por cartão; incluir o saldo já em `GET /accounts` (eliminando a chamada por conta no frontend); gerar os alertas de notificação só no job agendado, não a cada `GET /notifications`.

### A17 — Alertas falham ao abrir e ignoram a preferência do usuário
**Onde:** `backend/app/modules/notifications/service.py:78-81,138-140,148-165`; `backend/app/modules/notifications/domain.py:56,66-73`; `backend/app/modules/notifications/models.py:30-32`; `packages/app-ui/src/pages/notifications.rs:139-146,300`

6 aberturas simultâneas de `/notifications` com um alerta novo a gerar deram 5 erros 500 (`uq_notification_dedup`, falta `ON CONFLICT DO NOTHING`). Apagar o horário silencioso não é distinguível de "não mudou" (`payload.model_fields_set` não é consultado). A hora 99 foi aceita (falta `Field(ge=0, le=23)`). O horário silencioso compara contra UTC em vez do fuso do usuário (22h-7h vira 19h-4h em Brasília — falta `users.timezone`, default `America/Sao_Paulo`). A deduplicação do alerta de saldo negativo usa só o ID da conta, então toca uma única vez na vida (precisa de `period_scoped_id("negative-balance", conta, semana)`).

**Correção prevista:** `INSERT ... ON CONFLICT DO NOTHING` na dedup; ler `payload.model_fields_set` nas preferências; `Field(ge=0, le=23)` na hora; coluna `users.timezone`; `period_scoped_id` com janela semanal para o alerta de saldo negativo.

## Melhorias de conversão/UX — nenhuma corrigida ainda (U2-U16, 15 itens)

Nenhum item desta seção foi tocado nesta sessão. Lista completa (headings em `RELATORIO_SENIOR.md`, seção 3):

- **U2** — Enter não submete formulário; faltam `label`/`autocomplete` em login/cadastro (acessibilidade WCAG).
- **U3** — Não dá para informar a data ao lançar uma transação (usa sempre "hoje").
- **U4** — Sugestão automática de categoria grava um valor que a tela não reflete visualmente.
- **U5** — Previsão trata meses sem nenhum lançamento como "renda zero" em vez de excluí-los da média.
- **U6** — Destaques/insights afirmam coisas que os dados agregados não sustentam.
- **U7** — Tutorial (9 telas) prende o usuário se `/tutorial-complete` falhar; sem Esc, sem foco preso, sem `aria-modal`.
- **U8** — Ações da UI falham em silêncio (sem mensagem de erro visível).
- **U9** — Total a pagar no resumo ignora faturas de cartão e parcelas de dívida.
- **U10** — Painel diz "nenhuma conta" para quem já tem contas/cartões/obrigações cadastrados.
- **U11** — Dinheiro e datas fora do padrão brasileiro (formatação).
- **U12** — Gráficos sem legenda, sem valores visíveis, sem alternativa textual (acessibilidade).
- **U13** — Estados confusos na tela de cartões (carregando/vazio/erro mal diferenciados).
- **U14** — Falta gestão básica da conta (trocar senha fora do fluxo de MFA, etc.) e do planejamento.
- **U15** — Sem endereços de rota versionáveis, menu não marca item ativo após F5, queda de rede parece logout.
- **U16** — Título da aba é "dioxus | ⛺", sem `lang` declarado no HTML.

## Dívida técnica — nenhuma corrigida ainda (D1-D10, 10 itens)

- **D1** — Nenhum teste faz requisição HTTP de verdade nem roda como a role restrita por RLS (`db_session` conecta como dona das tabelas). Criar suíte com `ASGITransport` + role `smartbudget_app`.
- **D2** — FKs sem índice (`journal_entry_id` em `payments`/`obligations`/`card_purchases`, `journal_entries.reverses_entry_id`, `transactions.category_id`, `credit_cards.liability_account_id`) — cada exclusão de transação varre todas as tabelas de todos os usuários.
- **D3** — Políticas de RLS indiretas fazem `EXISTS` com junção em `journal_lines` (a maior tabela), avaliado por linha.
- **D4** — Listagens sem paginação (histórico completo baixado de uma vez, ordenado por criação, não pela data do gasto).
- **D5** — Nenhuma validação de moeda: uma conta em BRL aceitou despesa em USD.
- **D6** — Agendador roda em memória dentro do próprio processo da API; se cair no horário do job mensal, ele simplesmente não roda.
- **D7** — Argon2 síncrono bloqueia o event loop; e-mail inexistente não passa pela verificação de senha (timing attack para enumerar contas).
- **D8** — Dependências sem lockfile (só `>=`); `python-jose` instalado mas nunca usado.
- **D9** — Segredos em texto puro fora do `.gitignore`; projeto não está sob controle de versão Git.
- **D10** — Pastas de código morto, configuração sem efeito (`access_token_expire_minutes`), sessões/desafios vencidos nunca limpos do banco, documentação desatualizada.

## Status da suíte de testes

- Backend: `cd backend && source .venv/bin/activate && python -m pytest -q` → **339 passed, 2 skipped**.
- Frontend: `cargo check -p app-core -p app-ui` → compila sem erros.
- Migrações aplicadas até a revision mais recente (`alembic upgrade head` já rodado neste ambiente).

## Observação sobre D9

Este repositório **não está sob controle de versão Git** (confirmado no início da sessão). Isso significa que, até alguém rodar `git init` e fazer o primeiro commit, não há como reverter nenhuma mudança feita aqui — vale revisar o diff com calma antes de seguir para os itens U/D, que mexem em mais telas e lugares do que os B/A já corrigidos.
