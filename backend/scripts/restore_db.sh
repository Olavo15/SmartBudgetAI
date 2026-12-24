#!/usr/bin/env bash
# Restaura um backup gerado por backup_db.sh. Por padrão restaura num banco
# NOVO (sufixo _restore_check) em vez de sobrescrever o banco real, para que
# rodar este script a qualquer momento sirva como teste de integridade do
# backup sem risco — passe TARGET_DB=<nome> explicitamente para restaurar
# por cima de um banco existente (ex.: numa recuperação de desastre real).
set -euo pipefail

if [ "${1:-}" = "" ]; then
    echo "Uso: $0 <arquivo-de-backup.dump[.enc]> [TARGET_DB=nome_do_banco]" >&2
    exit 1
fi
DUMP_FILE="$1"
if [ ! -f "$DUMP_FILE" ]; then
    echo "Arquivo de backup não encontrado: $DUMP_FILE" >&2
    exit 1
fi

# A12: backup_db.sh agora sempre grava o dump cifrado (.dump.enc) — decifra
# para um arquivo temporário antes de restaurar, e apaga o texto puro ao
# final (`trap`, inclusive se o script falhar no meio do caminho).
DECRYPTED_TMP_FILE=""
cleanup_decrypted_tmp_file() {
    [ -n "$DECRYPTED_TMP_FILE" ] && rm -f "$DECRYPTED_TMP_FILE"
}
trap cleanup_decrypted_tmp_file EXIT

if [[ "$DUMP_FILE" == *.enc ]]; then
    BACKUP_ENCRYPTION_PASSPHRASE="${BACKUP_ENCRYPTION_PASSPHRASE:?defina BACKUP_ENCRYPTION_PASSPHRASE (a mesma usada para gerar este backup)}"
    DECRYPTED_TMP_FILE="$(mktemp)"
    echo "Decifrando $DUMP_FILE..."
    openssl enc -d -aes-256-cbc -pbkdf2 -salt -pass "pass:${BACKUP_ENCRYPTION_PASSPHRASE}" \
        -in "$DUMP_FILE" -out "$DECRYPTED_TMP_FILE"
    DUMP_FILE="$DECRYPTED_TMP_FILE"
fi

COMPOSE_SERVICE="${POSTGRES_SERVICE:-postgres}"
DB_USER="${POSTGRES_USER:-smartbudget}"
SOURCE_DB="${POSTGRES_DB:-smartbudget}"
TARGET_DB="${TARGET_DB:-${SOURCE_DB}_restore_check}"
# A12: precisa da MESMA senha já usada pela role de runtime (ver
# app/core/config.py: Settings.rls_app_password) — sem default inseguro
# aqui de propósito, igual aos outros segredos do projeto.
RLS_APP_PASSWORD="${RLS_APP_PASSWORD:?defina RLS_APP_PASSWORD (a mesma senha configurada em produção)}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

CONTAINER="$(docker compose ps -q "$COMPOSE_SERVICE" 2>/dev/null || true)"
if [ -z "$CONTAINER" ]; then
    CONTAINER="$(docker ps --filter "name=postgres" --format '{{.Names}}' | head -1)"
fi
if [ -z "$CONTAINER" ]; then
    echo "Não encontrei um container do Postgres rodando." >&2
    exit 1
fi

# A12: `app/core/rls.py` não importa mais nada do resto da aplicação (só
# monta texto de SQL) — dá pra chamá-lo com um Python qualquer do host,
# sem precisar do venv/dependências do backend instaladas, mantendo essa
# lista de GRANT/policy como fonte única (a mesma usada pela migração
# Alembic e pelos testes), em vez de duplicá-la aqui em SQL solto.
rls_setup_sql() {
    RLS_APP_PASSWORD="$RLS_APP_PASSWORD" python3 -c "
import os
import sys
sys.path.insert(0, '$SCRIPT_DIR')
from app.core.rls import all_setup_statements
print(';\n'.join(all_setup_statements(os.environ['RLS_APP_PASSWORD'])) + ';')
"
}

echo "Recriando banco de destino '$TARGET_DB' (container $CONTAINER)..."
docker exec "$CONTAINER" psql -U "$DB_USER" -d postgres -c "DROP DATABASE IF EXISTS ${TARGET_DB}"
docker exec "$CONTAINER" psql -U "$DB_USER" -d postgres -c "CREATE DATABASE ${TARGET_DB} OWNER ${DB_USER}"

# A12: a role de runtime (smartbudget_app) precisa EXISTIR antes da
# restauração — os GRANTs que o dump tenta reaplicar (ver nota abaixo
# sobre não usar mais --no-privileges) referenciam essa role pelo nome; se
# ela ainda não existe no cluster de destino (ex.: recuperação de desastre
# num servidor novo), o restore simplesmente pula esses GRANTs sem avisar.
echo "Garantindo que a role '${RLS_APP_ROLE:-smartbudget_app}' existe antes da restauração..."
docker exec -i "$CONTAINER" psql -U "$DB_USER" -d postgres -c "$(RLS_APP_PASSWORD="$RLS_APP_PASSWORD" python3 -c "
import os, sys
sys.path.insert(0, '$SCRIPT_DIR')
from app.core.rls import role_setup_statements
print(role_setup_statements(os.environ['RLS_APP_PASSWORD'])[0])
")"

echo "Restaurando $DUMP_FILE em '$TARGET_DB'..."
# A12: SEM --no-privileges — descartar os GRANTs feitos à role de runtime
# (smartbudget_app) é exatamente o que deixava o banco restaurado
# inacessível pela aplicação (toda consulta falhando com "permission
# denied") depois de promovido a banco principal. `--no-owner` continua
# aqui: a posse dos objetos deve ficar com $DB_USER (o dono real), não com
# quem rodou o pg_dump original.
docker exec -i "$CONTAINER" pg_restore -U "$DB_USER" -d "$TARGET_DB" --no-owner < "$DUMP_FILE"

echo "Reaplicando grants/políticas de RLS em '$TARGET_DB' (rede de segurança — garante o estado certo mesmo se o dump não tiver restaurado algum GRANT)..."
docker exec -i "$CONTAINER" psql -U "$DB_USER" -d "$TARGET_DB" -c "$(rls_setup_sql)"

echo "Validando acesso como a role de runtime (smartbudget_app)..."
docker exec -i "$CONTAINER" env PGPASSWORD="$RLS_APP_PASSWORD" psql -U smartbudget_app -d "$TARGET_DB" -c "SELECT 1" >/dev/null
echo "OK — a role de runtime consegue consultar '$TARGET_DB' depois da restauração."

echo "Restauração concluída em '$TARGET_DB'."
echo "Para promover a banco principal: pare a aplicação, renomeie/drope '$SOURCE_DB' e renomeie '$TARGET_DB' para '$SOURCE_DB'."
