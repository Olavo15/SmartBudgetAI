# O que falta de RELATORIO_SENIOR.md

Estado atual: **todos os itens corrigidos** — os 16 Bloqueadores de Lançamento (B1-B16), os 20 Riscos Altos (A1-A20), as 15 Melhorias de conversão/UX (U2-U16) e os 10 itens de Dívida Técnica (D1-D10).

## Itens corrigidos (referência rápida)

- **B1-B16, A1-A20:** núcleo financeiro, segurança (MFA, RLS, sessão), celular, fluxos sem saída — ver histórico do git (`git log --oneline`).
- **U2-U16:** acessibilidade (labels, autocomplete, Enter, aria), formatação BR, estados de erro/loading, paginação visual, perfil/gestão de conta.
- **D1:** suíte HTTP de ponta a ponta (`backend/tests/http/`) — `httpx.ASGITransport` contra a app real, autenticando como a role restrita `smartbudget_app` (não a role dona das tabelas). Cobre cadastro/login reais, rate limit por IP, uma rota de escrita por módulo, isolamento de RLS com dois usuários reais, e o cenário A2 (pagamentos paralelos na mesma obrigação) por requisições HTTP concorrentes de verdade.
- **D2:** índices CONCURRENTLY nas FKs de alto volume.
- **D3:** RLS direto (sem EXISTS/junção) em `journal_lines`, a maior tabela — FK composta garante que `user_id` nunca diverge do lançamento dono.
- **D4:** paginação por cursor (keyset) em transactions/payments/mensagens do SmartAI.
- **D5:** `post_entry` recusa lançamento cuja moeda não bate com a da conta.
- **D6:** agendador num processo separado da API (`app/workers/scheduler.py`), com `misfire_grace_time`/`coalesce` e registro de execução (`GET /ops/scheduler-runs`, admin).
- **D7:** Argon2 assíncrono (não bloqueia o event loop) + verificação contra hash fictício para e-mail inexistente (timing attack).
- **D8:** `python-jose` removido (nunca usado), `uv.lock` versionado, CI (`pip-audit` + `cargo audit`) em `.github/workflows/security-audit.yml`.
- **D9:** git iniciado, segredos de teste nunca versionados (confirmado no histórico completo).
- **D10:** pastas mortas removidas (`smartai-engine/`, `backend/app/integrations/`), config sem efeito removida, limpeza diária de sessões/desafios/tokens vencidos, documentação atualizada.

## Status da suíte de testes

- Backend: `cd backend && source .venv/bin/activate && python -m pytest -q` → **392 passed, 2 skipped** (os 2 skips exigem um Ollama local, fora deste ambiente).
- Migrações aplicadas até a revision mais recente (`alembic upgrade head`).
- O agendador roda como processo separado: `python -m app.workers.scheduler` (ver README.md) ou serviço `scheduler` no `docker-compose.yml`.
