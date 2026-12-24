#!/usr/bin/env bash
# Gera uma CA local e um certificado de servidor assinado por ela, para o
# backend servir HTTPS de verdade em desenvolvimento.
#
# Não existe autoridade certificadora pública para "localhost", então todo
# ambiente de dev precisa da sua própria CA. O cliente nativo (desktop)
# confia explicitamente nessa CA (ver packages/app-core/src/api.rs); o
# navegador (web) não tem como confiar automaticamente sem uma ferramenta
# como mkcert (indisponível aqui) — o aviso de certificado autoassinado é
# esperado e documentado em apps/web/README.md.
set -euo pipefail

CERTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/certs"
mkdir -p "$CERTS_DIR"
cd "$CERTS_DIR"

DAYS=3650

echo "Gerando CA local..."
openssl ecparam -genkey -name prime256v1 -noout -out ca.key
# `keyUsage=keyCertSign` é obrigatório: verificadores de TLS mais rígidos
# (o do Python, por exemplo) rejeitam uma CA sem essa extensão mesmo com
# basicConstraints=CA:TRUE.
openssl req -x509 -new -key ca.key -sha256 -days "$DAYS" \
    -subj "/CN=SmartBudget AI Local Dev CA" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -out ca.crt

echo "Gerando chave e CSR do servidor..."
openssl ecparam -genkey -name prime256v1 -noout -out server.key
openssl req -new -key server.key -subj "/CN=smartbudget-local" -out server.csr

cat > server.ext <<'EOF'
subjectAltName = DNS:localhost,IP:127.0.0.1,IP:0.0.0.0,IP:::1
basicConstraints = CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
EOF

echo "Assinando o certificado do servidor com a CA local..."
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
    -out server.crt -days "$DAYS" -sha256 -extfile server.ext

rm -f server.csr server.ext ca.srl
chmod 600 ca.key server.key

echo "Pronto. Arquivos gerados em $CERTS_DIR:"
ls -la "$CERTS_DIR"
