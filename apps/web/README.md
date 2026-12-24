# web

App web em Dioxus (Wasm), reaproveitando 100% das telas/lógica de
`packages/app-ui` — `src/main.rs` só renderiza `app_ui::App {}` com a
feature `web` do Dioxus.

## HTTPS e o aviso de certificado autoassinado

O backend roda com um certificado TLS autoassinado por uma CA local de
desenvolvimento (gerada por `backend/scripts/generate_dev_certs.sh` — ver
`backend/certs/`). O navegador não tem como confiar automaticamente nessa CA
(diferente do app desktop, que embute e confia nela explicitamente — ver
`apps/desktop/src/main.rs`).

Por isso, antes de usar o app web pela primeira vez (ou depois que os
certificados forem regenerados), é preciso:

1. Abrir `https://127.0.0.1:8010/api/v1/auth/me` diretamente no navegador.
2. Aceitar o aviso de "conexão não é particular" / "certificado inválido"
   (clicar em "Avançado" → "Continuar para 127.0.0.1").
3. Só então abrir o app web normalmente em `http://127.0.0.1:8080`.

Sem esse passo manual, as chamadas da página para a API falham silenciosamente
por causa da rejeição do certificado pelo navegador — isso é esperado e não é
um bug: é a limitação de não existir uma ferramenta como `mkcert` disponível
neste ambiente para registrar a CA local na lista de confiança do SO/navegador.

Em produção, com um certificado emitido por uma CA pública confiável, esse
passo deixa de ser necessário.

## Rodando

```sh
dx serve --platform web
```

## Build de release

Builds de release (`--release`) exigem a variável de ambiente
`SMARTBUDGET_API_URL` definida — sem ela, a compilação falha de propósito
(ver `packages/app-ui/src/lib.rs`), em vez de gerar um binário publicado que
aponta silenciosamente para `127.0.0.1` (B12):

```sh
SMARTBUDGET_API_URL=https://api.smartbudget.example/api/v1 dx bundle --platform web --release
```

A API de produção também precisa ter essa mesma origem (o domínio de onde o
app web publicado é servido) em `CORS_ALLOW_ORIGINS` no backend (ver
`backend/app/core/config.py`).
