use dioxus::prelude::*;

fn main() {
    dioxus::launch(RootApp);
}

#[component]
fn RootApp() -> Element {
    // O navegador não tem como confiar numa CA customizada (ver
    // ApiClient::new_with_trusted_ca) — por isso aqui não passamos
    // `trusted_ca_pem`. O backend serve HTTPS com certificado autoassinado;
    // visite https://127.0.0.1:8010 uma vez e aceite o aviso do navegador
    // antes de usar o app (ver apps/web/README.md).
    rsx! {
        app_ui::App {}
    }
}
