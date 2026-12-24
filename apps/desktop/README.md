# desktop

App desktop em Dioxus, reaproveitando 100% das telas/lógica de `packages/app-ui`
(a mesma UI compartilhada usada pelo app web) — `src/main.rs` renderiza
`app_ui::App` com a feature `desktop` do Dioxus.

## TLS

O backend serve HTTPS com um certificado autoassinado por uma CA local de
desenvolvimento (`backend/scripts/generate_dev_certs.sh`, saída em
`backend/certs/`). Diferente do navegador (ver `apps/web/README.md`), o app
desktop **confia explicitamente** nessa CA: `src/main.rs` embute
`backend/certs/ca.crt` via `include_bytes!` e passa para
`ApiClient::new_with_trusted_ca` (packages/app-core/src/api.rs), que valida o
certificado do servidor de verdade — não desliga a verificação de TLS.

Se os certificados forem regenerados (`generate_dev_certs.sh` de novo), é
preciso recompilar o app desktop para embutir a nova CA.

Essa CA de dev só é embutida/confiada em builds de **debug**
(`#[cfg(debug_assertions)]` em `src/main.rs`) — um build de release NUNCA a
embute (B12): quem tivesse a chave privada `backend/certs/ca.key` (gerada
localmente, não secreta) poderia interceptar o tráfego de qualquer instalação
que confiasse nela.

## Build de release

Builds de release exigem `SMARTBUDGET_API_URL` definida (um backend de
produção com certificado de uma CA pública confiável — sem isso a verificação
de TLS simplesmente falharia, já que a CA de dev não é embutida em release) —
sem a variável, a compilação falha de propósito (ver
`packages/app-ui/src/lib.rs`):

```sh
SMARTBUDGET_API_URL=https://api.smartbudget.example/api/v1 cargo build --release
```

## Status

Workspace Cargo independente (como `apps/mobile`), porque o renderer "desktop"
do Dioxus (via `wry`) exige um alvo nativo com GTK3/WebKit instalados no host,
incompatível com o alvo `wasm32-unknown-unknown` usado para checar o app web
na raiz do repositório.

Requer os pacotes de desenvolvimento do GTK3/WebKit:

```sh
sudo apt-get install -y libgtk-3-dev libwebkit2gtk-4.1-dev libglib2.0-dev \
    libjavascriptcoregtk-4.1-dev libsoup-3.0-dev
```

Depois disso, `cd apps/desktop && cargo run` abre a janela nativa.
