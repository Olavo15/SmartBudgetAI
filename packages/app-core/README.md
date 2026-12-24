# app-core

Biblioteca Rust com o cliente da API e os tipos compartilhados pelos apps web, desktop e Android. Não depende do Dioxus nem contém interface.

| Arquivo | Conteúdo |
|---|---|
| `src/api.rs` | `ApiClient`, com um método por operação da API |
| `src/types.rs` | Tipos das requisições e respostas |
| `src/error.rs` | `ApiError`, com mensagens seguras para exibir ao usuário |
| `src/token_store.rs` | Persistência do token de sessão |

## Diferenças entre plataformas

| | Web (`wasm32`) | Desktop e Android |
|---|---|---|
| Token de sessão | `localStorage` | Arquivo `smartbudget-ai/session_token` no diretório de dados do usuário |
| CA própria | Não suportada; quem valida o certificado é o navegador | `ApiClient::new_with_trusted_ca` |

Token em `localStorage` fica exposto em caso de XSS. Esse risco é conhecido e está documentado em `src/token_store.rs`.

## Testes

Os testes de TLS fazem chamadas reais, então exigem o backend rodando com HTTPS em `https://127.0.0.1:8010` e os certificados gerados por `backend/scripts/generate_dev_certs.sh`. Na raiz do repositório:

```bash
cargo test -p app-core
```
