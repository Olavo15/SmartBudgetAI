# app-ui

Interface em Dioxus 0.7.10 compartilhada pelos apps web, desktop e Android. Cada app em `apps/` só inicializa a plataforma e renderiza `app_ui::App`.

| Caminho | Conteúdo |
|---|---|
| `src/lib.rs` | Componente `App`, restauração da sessão e escolha da tela |
| `src/view.rs` | Enum `View`, com as telas navegáveis |
| `src/api_state.rs` | `ApiState`: cliente da API e usuário logado, compartilhados por contexto |
| `src/pages/` | Uma tela por arquivo |
| `src/components/` | Estrutura do app, telas de autenticação, ícones e tutorial |
| `src/money.rs`, `src/date_fmt.rs` | Valores em reais e datas em português |
| `assets/` | CSS e imagens |

## Adicionar uma tela

1. Crie o componente em `src/pages/` e exporte-o em `src/pages/mod.rs`.
2. Acrescente uma variante a `View`, em `src/view.rs`.
3. Trate a variante no `match` de `App`, em `src/lib.rs`.
4. Inclua o item de navegação em `src/components/app_shell.rs`.

## Endereço da API

Em debug, os apps usam `https://127.0.0.1:8010/api/v1`. Em release, a variável `SMARTBUDGET_API_URL` é obrigatória durante a compilação, que falha sem ela.

## Verificar a compilação

Na raiz do repositório:

```bash
cargo check -p app-ui
```
