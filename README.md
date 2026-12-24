# SmartBudget AI

Plataforma de gestão financeira pessoal com motor de IA. Ver [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) para a arquitetura completa.

## Status

Fases 1-7 do roadmap concluídas (núcleo financeiro, IA conversacional, proativa, desktop, mobile Android) — ver [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) seção 12. Segurança básica implementada: MFA (TOTP), Row-Level Security no Postgres, TLS e backup/restauração (ver abaixo). Rascunho de conformidade LGPD em [docs/LGPD.md](docs/LGPD.md) (sem validação jurídica ainda). Open Finance e fine-tuning continuam fora de escopo (sem conta de provedor / GPU disponíveis neste ambiente).

## Backend

```bash
cp .env.example .env
docker compose up -d postgres redis
cd backend
pip install -e ".[dev]"
alembic upgrade head
./scripts/generate_dev_certs.sh   # gera a CA local e o certificado do servidor (uma vez)
uvicorn app.main:app --reload --port 8010 --ssl-keyfile certs/server.key --ssl-certfile certs/server.crt
```

O backend passa a servir em `https://127.0.0.1:8010`. Para rodar sem TLS (mais simples, mas não reflete produção), basta omitir as duas flags `--ssl-*`.

### Agendador (jobs diário/semanal/mensal/limpeza)

Processo separado da API (D6 — ver `app/workers/scheduler.py`): um deploy, restart ou crash da API não deve fazer um job agendado (ex.: o mensal, às 08:00 UTC do dia 1) deixar de rodar. Precisa estar de pé para alertas proativos, geração de obrigações recorrentes, atualização de indicadores econômicos e limpeza de sessões/desafios de MFA vencidos:

```bash
cd backend
python -m app.workers.scheduler
```

As últimas execuções (sucesso/falha) ficam em `GET /api/v1/ops/scheduler-runs` (requer usuário administrador).

### Testes do backend

```bash
cd backend
pytest
```

### Backup e restauração do banco

```bash
cd backend
export BACKUP_ENCRYPTION_PASSPHRASE=...              # guarde-a fora deste servidor — sem ela, o backup é inútil
export RLS_APP_PASSWORD=...                          # a mesma senha configurada em produção (Settings.rls_app_password)
./scripts/backup_db.sh                               # gera backend/backups/smartbudget_<timestamp>.dump.enc (cifrado)
./scripts/restore_db.sh backups/<arquivo>.dump.enc   # restaura num banco smartbudget_restore_check, sem tocar no principal
```

`restore_db.sh` sempre restaura num banco de verificação (sufixo `_restore_check`) por padrão — rodar o script é, por si só, um teste de integridade do backup, e termina validando o acesso como a role de runtime (`smartbudget_app`), não só como dono do banco. Para uma recuperação de desastre de verdade (sobrescrever o banco principal), defina `TARGET_DB=smartbudget` explicitamente. Mantém os últimos 14 backups por padrão (`BACKUP_KEEP_LAST`). Para enviar o backup cifrado para fora deste servidor, defina `BACKUP_OFFSITE_UPLOAD_CMD` com o comando de upload (ex.: `aws s3 cp`, `rclone copy`) — sem isso, o backup só existe neste host.

## Web (Rust/Dioxus)

Requer toolchain Rust (`rustup`), alvo `wasm32-unknown-unknown` e `dioxus-cli` (`dx`) na versão **0.7.10** (precisa bater exatamente com a versão da crate `dioxus` usada em `apps/web/Cargo.toml`; a `dx` 0.7.11 não tem uma crate `dioxus` correspondente publicada).

```bash
rustup target add wasm32-unknown-unknown
cargo install dioxus-cli --version 0.7.10 --locked

# com o backend rodando em https://127.0.0.1:8010 (DEFAULT_API_BASE_URL em packages/app-ui/src/lib.rs)
cd apps/web
dx serve --port 8080
```

O backend usa um certificado TLS autoassinado — veja [apps/web/README.md](apps/web/README.md) para o passo manual (único) de aceitar o aviso do navegador antes do primeiro uso.

## Desktop (Rust/Dioxus)

Ver [apps/desktop/README.md](apps/desktop/README.md) — reaproveita a mesma UI do app web, mas roda como janela nativa (GTK3/WebKit) e confia explicitamente na CA local de desenvolvimento (sem desligar a verificação de TLS).

## Mobile — Android (Rust/Dioxus)

Ver [apps/mobile/README.md](apps/mobile/README.md) — reaproveita a mesma UI do app web/desktop, compila e empacota um APK Android real (Android SDK/NDK). Não testado em emulador/aparelho real neste ambiente (sem suporte a KVM). `apps/mobile` é um workspace Cargo independente (fora do workspace raiz).
