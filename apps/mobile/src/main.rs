use dioxus::prelude::*;

// CA local gerada por backend/scripts/generate_dev_certs.sh — só existe em
// desenvolvimento, e só é embutida/confiada em builds de debug (ver
// `#[cfg(debug_assertions)]` abaixo). Mesmo padrão do desktop (apps/desktop/
// src/main.rs) — sem isso, o app mobile não conseguia validar o certificado
// autoassinado do backend de dev e não tem navegador para o usuário clicar
// em "aceitar mesmo assim". Em produção, com um certificado emitido por uma
// CA pública confiável, isto não é necessário — e NÃO PODE ir parar num
// binário de release: qualquer release que confiasse nela (mesmo sem usar)
// deixaria quem tivesse a chave privada dessa CA (`backend/certs/ca.key`,
// gerada localmente e nunca pensada para ficar secreta) apto a interceptar
// o tráfego de quem instalou o app (ver ApiClient::new_with_trusted_ca em
// packages/app-core/src/api.rs).
#[cfg(debug_assertions)]
const DEV_CA_PEM: &[u8] = include_bytes!("../../../backend/certs/ca.crt");

fn main() {
    dioxus::launch(RootApp);
}

#[component]
fn RootApp() -> Element {
    #[cfg(debug_assertions)]
    let app = rsx! {
        app_ui::App {
            base_url: app_ui::DEFAULT_API_BASE_URL.to_string(),
            trusted_ca_pem: DEV_CA_PEM.to_vec(),
        }
    };
    #[cfg(not(debug_assertions))]
    let app = rsx! {
        app_ui::App { base_url: app_ui::DEFAULT_API_BASE_URL.to_string() }
    };
    app
}
