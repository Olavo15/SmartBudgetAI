#!/usr/bin/env bash
# Backup real do Postgres via `pg_dump` (formato custom, compactado),
# rodando dentro do container do Docker Compose — não depende de ter o
# cliente `postgresql-client` instalado no host.
set -euo pipefail

COMPOSE_SERVICE="${POSTGRES_SERVICE:-postgres}"
DB_USER="${POSTGRES_USER:-smartbudget}"
DB_NAME="${POSTGRES_DB:-smartbudget}"
KEEP_LAST="${BACKUP_KEEP_LAST:-14}"
# A12: sem default inseguro de propósito — um dump de produção contém
# TODO dado pessoal de todo usuário (ver docs/LGPD.md); sem senha, ficava
# em texto puro no mesmo host do banco, onde qualquer acesso de leitura ao
# disco (ou a um backup esquecido num lugar errado) já é o vazamento todo.
BACKUP_ENCRYPTION_PASSPHRASE="${BACKUP_ENCRYPTION_PASSPHRASE:?defina BACKUP_ENCRYPTION_PASSPHRASE (guarde-a fora deste servidor — sem ela, o backup é inútil)}"

BACKUP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/backups"
mkdir -p "$BACKUP_DIR"

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="$BACKUP_DIR/${DB_NAME}_${TIMESTAMP}.dump.enc"

CONTAINER="$(docker compose ps -q "$COMPOSE_SERVICE" 2>/dev/null || true)"
if [ -z "$CONTAINER" ]; then
    # Fallback para quando o compose não está no diretório atual (ex.: já
    # rodando via `docker run` direto, como neste ambiente de dev).
    CONTAINER="$(docker ps --filter "name=postgres" --format '{{.Names}}' | head -1)"
fi
if [ -z "$CONTAINER" ]; then
    echo "Não encontrei um container do Postgres rodando." >&2
    exit 1
fi

echo "Gerando backup cifrado de '$DB_NAME' (container $CONTAINER) em $OUT_FILE..."
# A12: o dump bruto nunca toca o disco em texto puro — passa direto do
# `pg_dump` para o `openssl enc` via pipe, e só o resultado cifrado é
# gravado. Restaurar exige decifrar primeiro: `openssl enc -d -aes-256-cbc
# -pbkdf2 -salt -in arquivo.dump.enc -out arquivo.dump -pass
# pass:"$BACKUP_ENCRYPTION_PASSPHRASE"`, depois `restore_db.sh` normal.
docker exec "$CONTAINER" pg_dump -U "$DB_USER" -d "$DB_NAME" --format=custom --compress=9 \
    | openssl enc -aes-256-cbc -pbkdf2 -salt -pass "pass:${BACKUP_ENCRYPTION_PASSPHRASE}" -out "$OUT_FILE"

SIZE="$(du -h "$OUT_FILE" | cut -f1)"
echo "Backup concluído: $OUT_FILE ($SIZE)"

# A12: "no mesmo host" era a outra metade do problema — um disco corrompido
# ou um incidente no próprio servidor levava banco E backup junto. Sem uma
# integração de armazenamento específica configurada neste projeto, o envio
# para fora do servidor fica a cargo de um comando externo (ex.: `aws s3
# cp`, `rclone copy`, `rsync` para outro host) definido por quem opera o
# ambiente — se `BACKUP_OFFSITE_UPLOAD_CMD` estiver definido, ele roda
# recebendo o caminho do arquivo cifrado como único argumento.
if [ -n "${BACKUP_OFFSITE_UPLOAD_CMD:-}" ]; then
    echo "Enviando backup para fora do servidor via: $BACKUP_OFFSITE_UPLOAD_CMD"
    eval "$BACKUP_OFFSITE_UPLOAD_CMD" "$(printf '%q' "$OUT_FILE")"
else
    echo "Aviso: BACKUP_OFFSITE_UPLOAD_CMD não configurado — o backup só existe neste host." >&2
fi

# Mantém só os N backups mais recentes.
ls -1t "$BACKUP_DIR"/"${DB_NAME}"_*.dump.enc 2>/dev/null | tail -n +$((KEEP_LAST + 1)) | xargs -r rm -f --
