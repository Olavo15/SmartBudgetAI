use dioxus::prelude::*;

use crate::api_state::{ApiState, LoginOutcome};
use crate::components::icons::{IconArrowRight, IconEye, IconLock, IconMail};
use crate::components::AuthShell;

const ROBOT_MASCOT: Asset = asset!("/assets/robot-mascot.png");

#[component]
pub fn LoginPage(
    on_login: EventHandler<()>,
    on_switch: EventHandler<()>,
    on_forgot_password: EventHandler<()>,
) -> Element {
    let api = use_context::<ApiState>();
    let mut email = use_signal(String::new);
    let mut password = use_signal(String::new);
    let mut show_password = use_signal(|| false);
    let mut remember_me = use_signal(|| false);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);
    let mut mfa_challenge_token = use_signal(|| None::<String>);

    let submit = move |event: FormEvent| {
        event.prevent_default();
        let api = api.clone();
        let email_value = email();
        let password_value = password();
        let remember_me_value = remember_me();
        spawn(async move {
            is_loading.set(true);
            error.set(None);
            match api.login(&email_value, &password_value, remember_me_value).await {
                Ok(LoginOutcome::LoggedIn) => on_login.call(()),
                Ok(LoginOutcome::MfaRequired { challenge_token }) => {
                    mfa_challenge_token.set(Some(challenge_token))
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    if let Some(challenge_token) = mfa_challenge_token() {
        return rsx! {
            MfaChallengeForm {
                challenge_token,
                remember_me: remember_me(),
                on_verified: move |_| on_login.call(()),
                on_back: move |_| mfa_challenge_token.set(None),
            }
        };
    }

    rsx! {
        AuthShell {
            div { class: "auth-mascot",
                img { class: "mascot-image", src: ROBOT_MASCOT, alt: "Mascote SmartBudget AI" }
                div { class: "speech-bubble",
                    p { "Olá! 👋" }
                    p { "Pronto para organizar suas finanças com a nossa IA?" }
                }
            }

            h2 { class: "auth-heading", "Acesse sua conta" }
            p { class: "auth-subtext",
                "Continue de onde parou e tenha o controle total da sua vida financeira."
            }

            form { onsubmit: submit,
                label { class: "visually-hidden", r#for: "login-email", "E-mail" }
                div { class: "input-group",
                    span { class: "input-icon", IconMail {} }
                    input {
                        id: "login-email",
                        r#type: "email",
                        placeholder: "E-mail",
                        autocomplete: "email",
                        value: "{email}",
                        oninput: move |event| email.set(event.value()),
                    }
                }
                label { class: "visually-hidden", r#for: "login-password", "Senha" }
                div { class: "input-group",
                    span { class: "input-icon", IconLock {} }
                    input {
                        id: "login-password",
                        r#type: if show_password() { "text" } else { "password" },
                        placeholder: "Senha",
                        autocomplete: "current-password",
                        value: "{password}",
                        oninput: move |event| password.set(event.value()),
                    }
                    button {
                        r#type: "button",
                        class: "input-icon-toggle",
                        "aria-label": if show_password() { "Ocultar senha" } else { "Mostrar senha" },
                        onclick: move |_| show_password.set(!show_password()),
                        IconEye { open: show_password() }
                    }
                }

                div { class: "checkbox-row spread",
                    label { class: "checkbox-label",
                        input {
                            r#type: "checkbox",
                            checked: remember_me(),
                            onchange: move |event| remember_me.set(event.checked()),
                        }
                        "Lembrar de mim"
                    }
                    button {
                        r#type: "button",
                        class: "switch-link",
                        onclick: move |_| on_forgot_password.call(()),
                        "Esqueceu sua senha?",
                    }
                }

                if let Some(message) = error() {
                    p { class: "error", role: "alert", "{message}" }
                }

                button { class: "btn-primary", r#type: "submit", disabled: is_loading(),
                    "Entrar"
                    IconArrowRight {}
                }
            }

            p { class: "switch-line",
                "Ainda não tem uma conta? "
                button { class: "switch-link", onclick: move |_| on_switch.call(()), "Criar conta" }
            }
        }
    }
}

#[component]
fn MfaChallengeForm(
    challenge_token: String,
    remember_me: bool,
    on_verified: EventHandler<()>,
    on_back: EventHandler<()>,
) -> Element {
    let api = use_context::<ApiState>();
    let mut code = use_signal(String::new);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    let submit = move |event: FormEvent| {
        event.prevent_default();
        let api = api.clone();
        let challenge_token = challenge_token.clone();
        let code_value = code();
        spawn(async move {
            is_loading.set(true);
            error.set(None);
            match api.verify_mfa(&challenge_token, &code_value, remember_me).await {
                Ok(()) => on_verified.call(()),
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    rsx! {
        AuthShell {
            h2 { class: "auth-heading", "Verificação em duas etapas" }
            p { class: "auth-subtext",
                "Abra seu app autenticador e digite o código de 6 dígitos para entrar. Perdeu o acesso ao \
                app? Digite em vez disso um dos seus códigos de recuperação (formato XXXX-XXXX)."
            }

            form { onsubmit: submit,
                label { class: "visually-hidden", r#for: "mfa-code", "Código de verificação" }
                div { class: "input-group",
                    input {
                        id: "mfa-code",
                        r#type: "text",
                        placeholder: "Código de 6 dígitos ou código de recuperação",
                        autocomplete: "one-time-code",
                        maxlength: "9",
                        value: "{code}",
                        oninput: move |event| code.set(event.value()),
                    }
                }

                if let Some(message) = error() {
                    p { class: "error", role: "alert", "{message}" }
                }

                button { class: "btn-primary", r#type: "submit", disabled: is_loading(), "Verificar" }
            }

            p { class: "switch-line",
                button { class: "switch-link", onclick: move |_| on_back.call(()), "Voltar ao login" }
            }
        }
    }
}
