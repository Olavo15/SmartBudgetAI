# O que falta de RELATORIO_SENIOR.md

Estado atual: todos os **16 Bloqueadores de Lançamento (B1-B16)**, os **20 Riscos Altos (A1-A20)**, as **15 Melhorias de conversão/UX (U2-U16)** e **9 dos 10 itens de Dívida Técnica (D2-D10)** foram corrigidos. Só falta **D1**.

## Dívida técnica ainda pendente (1 de 10)

### D1 — Suíte de testes sem HTTP real nem role restrita por RLS
**Onde:** `backend/tests/conftest.py:47-79`; `backend/tests/integration/test_rls_enforcement.py:136-158`

Nenhum teste do projeto faz requisição HTTP de verdade (via ASGI) nem roda como a role restrita `smartbudget_app` — a fixture `db_session`, usada pela maioria dos testes de integração, conecta como a role DONA das tabelas, para a qual RLS não se aplica. Isso significa que bugs que só aparecem numa requisição HTTP real (serialização, validação de schema Pydantic na borda, RLS de verdade aplicada, middlewares, tratamento de exceção global) não são pegos pela suíte — vários dos bugs [API] do relatório original só foram reproduzidos testando manualmente contra o servidor rodando, não pelos testes automatizados.

**Correção prevista:** suíte complementar usando `httpx.ASGITransport` (requisição HTTP de verdade contra a app, sem subir um servidor de rede) autenticando como a role `smartbudget_app` de verdade, cobrindo pelo menos uma rota de escrita por módulo e os cenários de concorrência já testados em B/A2 (ex.: pagamentos/aportes/compras paralelas), desta vez pela camada HTTP completa.

## Itens já corrigidos (referência rápida)

- **B1-B16, A1-A20:** núcleo financeiro, segurança (MFA, RLS, sessão), celular, fluxos sem saída — ver histórico do git (`git log --oneline`).
- **U2-U16:** acessibilidade (labels, autocomplete, Enter, aria), formatação BR, estados de erro/loading, paginação visual, perfil/gestão de conta.
- **D2-D10:** índices de FK (D2), RLS direto em `journal_lines` (D3), paginação por cursor (D4), validação de moeda (D5), worker separado para o agendador (D6), Argon2 assíncrono + timing attack (D7), lockfile + CI de auditoria (D8), git iniciado e segredos nunca versionados (D9), pastas mortas/config morta/limpeza de sessões vencidas (D10).

## Status da suíte de testes

- Backend: `cd backend && source .venv/bin/activate && python -m pytest -q` → **368 passed, 2 skipped** (os 2 skips exigem um Ollama local, fora deste ambiente).
- Migrações aplicadas até a revision mais recente (`alembic upgrade head`).
- O agendador agora é um processo separado: `python -m app.workers.scheduler` (ver README.md).
