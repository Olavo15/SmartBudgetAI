use dioxus::prelude::*;

pub mod api_state;
pub mod components;
pub mod date_fmt;
pub mod money;
pub mod pages;
pub mod view;

use api_state::{ApiState, SessionRestoreOutcome};
use components::{AppShell, TutorialOverlay};
use pages::{
    AccountsPage, CardsPage, ChatPage, DashboardPage, LoginPage, NotificationsPage,
    PasswordResetPage, PlanningPage, ReacceptTermsPage, RegisterPage, ReportsPage, SecurityPage,
    TransactionsPage, UpcomingPage,
};
use view::View;

// B12: um build de release sem `SMARTBUDGET_API_URL` definida em tempo de
// compilação apontaria para a própria máquina de quem instalou o app — ou
// seja, para NENHUM backend de verdade. Em debug, mantém o endereço do
// backend de desenvolvimento local; fora de debug, a ausência da variável
// de ambiente falha a COMPILAÇÃO (não é um panic em runtime) via o
// `panic!` dentro deste `const` — ver apps/web, apps/desktop e apps/mobile
// para como `SMARTBUDGET_API_URL` é passada no build de release.
#[cfg(debug_assertions)]
pub const DEFAULT_API_BASE_URL: &str = "https://127.0.0.1:8010/api/v1";

#[cfg(not(debug_assertions))]
pub const DEFAULT_API_BASE_URL: &str = match option_env!("SMARTBUDGET_API_URL") {
    Some(url) => url,
    None => panic!(
        "SMARTBUDGET_API_URL precisa ser definida em builds de release (ex.: \
         SMARTBUDGET_API_URL=https://api.smartbudget.example/api/v1 dx bundle --release) — \
         sem isso, o app publicado apontaria para 127.0.0.1 na máquina de quem o instalou."
    ),
};

const MAIN_CSS: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/assets/main.css"));

// U16: o título estático de `apps/web/Dioxus.toml` ("SmartBudget AI") serve
// de base para a aba/favoritos, mas sem atualizar por tela o usuário não
// sabe em qual parte do app está ao alternar entre abas abertas.
fn view_title(view: View) -> &'static str {
    match view {
        View::Login => "Entrar · SmartBudget AI",
        View::Register => "Criar conta · SmartBudget AI",
        View::PasswordReset => "Recuperar senha · SmartBudget AI",
        View::Dashboard => "Painel · SmartBudget AI",
        View::Accounts => "Contas · SmartBudget AI",
        View::Transactions => "Transações · SmartBudget AI",
        View::Notifications => "Notificações · SmartBudget AI",
        View::Planning => "Orçamento e metas · SmartBudget AI",
        View::Chat => "SmartAI · SmartBudget AI",
        View::Cards => "Cartões · SmartBudget AI",
        View::Upcoming => "Vencimentos e dívidas · SmartBudget AI",
        View::Reports => "Relatórios · SmartBudget AI",
        View::Security => "Segurança · SmartBudget AI",
    }
}

#[component]
pub fn App(
    #[props(default)] base_url: Option<String>,
    #[props(default)] trusted_ca_pem: Option<Vec<u8>>,
) -> Element {
    let api = use_context_provider(|| {
        let url = base_url.clone().unwrap_or_else(|| DEFAULT_API_BASE_URL.to_string());
        match &trusted_ca_pem {
            Some(pem) => ApiState::new_with_trusted_ca(&url, pem)
                .expect("certificado de CA local inválido (ver backend/scripts/generate_dev_certs.sh)"),
            None => ApiState::new(&url),
        }
    });
    let mut view = use_signal(|| View::Login);
    let mut show_tutorial = use_signal(|| false);
    let mut retry_restore = use_signal(|| 0u32);

    // Tenta restaurar a sessão a partir do token persistido (ver
    // app_core::token_store) antes de decidir entre login e dashboard — sem
    // isso, um F5 (web) ou reinício do app (desktop/mobile) sempre caía na
    // tela de login mesmo com uma sessão de 30 dias ainda válida no servidor.
    let session_restore = use_resource(move || {
        let _ = retry_restore();
        async move { api.restore_session().await }
    });

    match &*session_restore.read() {
        None => {
            return rsx! {
                style { {MAIN_CSS} }
                div { class: "page", p { "Carregando..." } }
            };
        }
        // U15: antes, qualquer falha ao restaurar a sessão (inclusive a API
        // estar fora do ar) caía direto na tela de login — indistinguível
        // de um logout de verdade, mesmo com o token de 30 dias intacto
        // (ver ApiState::restore_session). Mostra um aviso de conexão
        // específico, com um jeito de tentar de novo sem precisar recarregar
        // a página inteira.
        Some(SessionRestoreOutcome::NetworkError) => {
            return rsx! {
                style { {MAIN_CSS} }
                div { class: "page auth-shell",
                    div { class: "card",
                        h2 { "Sem conexão" }
                        p { "Não foi possível falar com o servidor do SmartBudget AI. Verifique sua internet e tente de novo." }
                        button {
                            class: "btn-primary",
                            onclick: move |_| retry_restore.set(retry_restore() + 1),
                            "Tentar de novo",
                        }
                    }
                }
            };
        }
        Some(SessionRestoreOutcome::Restored | SessionRestoreOutcome::NoSavedSession) => {}
    }

    rsx! {
        style { {MAIN_CSS} }
        document::Title { "{view_title(view())}" }
        if !api.is_authenticated() {
            {match view() {
                View::Register => rsx! {
                    RegisterPage {
                        on_login: move |_| view.set(View::Dashboard),
                        on_switch: move |_| view.set(View::Login),
                    }
                },
                View::PasswordReset => rsx! {
                    PasswordResetPage {
                        on_done: move |_| view.set(View::Login),
                        on_back: move |_| view.set(View::Login),
                    }
                },
                _ => rsx! {
                    LoginPage {
                        on_login: move |_| view.set(View::Dashboard),
                        on_switch: move |_| view.set(View::Register),
                        on_forgot_password: move |_| view.set(View::PasswordReset),
                    }
                },
            }}
        } else if api.needs_terms_reaccept() {
            // BL-07: bloqueia o resto do app até aceitar a versão vigente
            // dos Termos — ver ApiState::needs_terms_reaccept.
            ReacceptTermsPage { on_accepted: move |_| {} }
        } else {
            AppShell {
                active: view(),
                on_navigate: move |next| view.set(next),
                on_open_tutorial: move |_| show_tutorial.set(true),
                on_logout: move |_| {
                    api.logout();
                    view.set(View::Login);
                },
                {match view() {
                    View::Accounts => rsx! { AccountsPage {} },
                    View::Transactions => rsx! { TransactionsPage {} },
                    View::Notifications => rsx! { NotificationsPage {} },
                    View::Planning => rsx! { PlanningPage {} },
                    View::Chat => rsx! { ChatPage {} },
                    View::Cards => rsx! { CardsPage {} },
                    View::Upcoming => rsx! { UpcomingPage {} },
                    View::Reports => rsx! { ReportsPage {} },
                    View::Security => rsx! { SecurityPage {} },
                    _ => rsx! { DashboardPage { on_navigate: move |next| view.set(next) } },
                }}
            }
            if show_tutorial() || api.needs_tutorial() {
                TutorialOverlay { on_close: move |_| show_tutorial.set(false) }
            }
        }
    }
}
