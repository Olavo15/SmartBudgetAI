use dioxus::prelude::*;

use crate::api_state::ApiState;
use crate::components::icons::{IconCheck, IconEye, IconLock, IconMail, IconPerson, IconPersonPlus};
use crate::components::AuthShell;
use crate::pages::legal::CURRENT_TERMS_VERSION;
use crate::pages::LegalPage;

#[component]
pub fn RegisterPage(on_login: EventHandler<()>, on_switch: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut name = use_signal(String::new);
    let mut email = use_signal(String::new);
    let mut password = use_signal(String::new);
    let mut confirm_password = use_signal(String::new);
    let mut show_password = use_signal(|| false);
    let mut show_confirm = use_signal(|| false);
    let mut accepted_terms = use_signal(|| false);
    let mut show_legal = use_signal(|| false);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    if show_legal() {
        return rsx! { LegalPage { on_back: move |_| show_legal.set(false) } };
    }

    let has_min_length = password().len() >= 8;
    let has_uppercase = password().chars().any(|c| c.is_ascii_uppercase());
    let has_digit = password().chars().any(|c| c.is_ascii_digit());
    let has_special = password().chars().any(|c| !c.is_ascii_alphanumeric());
    let passwords_match = !password().is_empty() && password() == confirm_password();
    let can_submit = has_min_length
        && has_uppercase
        && has_digit
        && has_special
        && passwords_match
        && accepted_terms()
        && !name().trim().is_empty()
        && !email().trim().is_empty();

    let submit = move |event: FormEvent| {
        event.prevent_default();
        let api = api.clone();
        let name_value = name();
        let email_value = email();
        let password_value = password();
        spawn(async move {
            is_loading.set(true);
            error.set(None);
            // Conta recém-criada nunca tem MFA ativado ainda, então o login
            // sempre completa de uma vez (sem segundo fator) aqui.
            match api
                .register_and_login(&email_value, &password_value, &name_value, CURRENT_TERMS_VERSION)
                .await
            {
                Ok(_) => on_login.call(()),
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    rsx! {
        AuthShell {
            h2 { class: "auth-heading", "Criar sua conta" }
            p { class: "auth-subtext", "Comece agora a usar a IA que cuida do seu dinheiro." }

            form { onsubmit: submit,
                label { class: "visually-hidden", r#for: "register-name", "Nome completo" }
                div { class: "input-group",
                    span { class: "input-icon", IconPerson {} }
                    input {
                        id: "register-name",
                        placeholder: "Nome completo",
                        autocomplete: "name",
                        value: "{name}",
                        oninput: move |event| name.set(event.value()),
                    }
                }
                label { class: "visually-hidden", r#for: "register-email", "E-mail" }
                div { class: "input-group",
                    span { class: "input-icon", IconMail {} }
                    input {
                        id: "register-email",
                        r#type: "email",
                        placeholder: "E-mail",
                        autocomplete: "email",
                        value: "{email}",
                        oninput: move |event| email.set(event.value()),
                    }
                }
                label { class: "visually-hidden", r#for: "register-password", "Senha" }
                div { class: "input-group",
                    span { class: "input-icon", IconLock {} }
                    input {
                        id: "register-password",
                        r#type: if show_password() { "text" } else { "password" },
                        placeholder: "Senha",
                        autocomplete: "new-password",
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
                label { class: "visually-hidden", r#for: "register-confirm-password", "Confirmar senha" }
                div { class: "input-group",
                    span { class: "input-icon", IconLock {} }
                    input {
                        id: "register-confirm-password",
                        r#type: if show_confirm() { "text" } else { "password" },
                        placeholder: "Confirmar senha",
                        autocomplete: "new-password",
                        value: "{confirm_password}",
                        oninput: move |event| confirm_password.set(event.value()),
                    }
                    button {
                        r#type: "button",
                        class: "input-icon-toggle",
                        "aria-label": if show_confirm() { "Ocultar confirmação de senha" } else { "Mostrar confirmação de senha" },
                        onclick: move |_| show_confirm.set(!show_confirm()),
                        IconEye { open: show_confirm() }
                    }
                }
                if !confirm_password().is_empty() && !passwords_match {
                    p { class: "error", role: "alert", "As senhas não coincidem." }
                }

                div { class: "password-checklist",
                    RequirementRow { satisfied: has_min_length, text: "Pelo menos 8 caracteres".to_string() }
                    RequirementRow { satisfied: has_uppercase, text: "Uma letra maiúscula".to_string() }
                    RequirementRow { satisfied: has_digit, text: "Um número".to_string() }
                    RequirementRow {
                        satisfied: has_special,
                        text: "Um caractere especial (ex.: @, #, $)".to_string(),
                    }
                }

                label { class: "checkbox-row terms-row",
                    input {
                        r#type: "checkbox",
                        checked: accepted_terms(),
                        onchange: move |event| accepted_terms.set(event.checked()),
                    }
                    span {
                        "Li e concordo com os "
                        button {
                            r#type: "button",
                            class: "switch-link inline-link",
                            onclick: move |event| {
                                event.stop_propagation();
                                show_legal.set(true);
                            },
                            "Termos de Uso",
                        }
                        " e a "
                        button {
                            r#type: "button",
                            class: "switch-link inline-link",
                            onclick: move |event| {
                                event.stop_propagation();
                                show_legal.set(true);
                            },
                            "Política de Privacidade",
                        }
                        "."
                    }
                }

                if let Some(message) = error() {
                    p { class: "error", role: "alert", "{message}" }
                }

                button {
                    class: "btn-primary",
                    r#type: "submit",
                    disabled: !can_submit || is_loading(),
                    IconPersonPlus {}
                    "Criar conta"
                }
            }

            p { class: "switch-line",
                "Já tem uma conta? "
                button { class: "switch-link", onclick: move |_| on_switch.call(()), "Fazer login" }
            }
        }
    }
}

#[component]
fn RequirementRow(satisfied: bool, text: String) -> Element {
    rsx! {
        div { class: if satisfied { "requirement satisfied" } else { "requirement" },
            IconCheck {}
            span { "{text}" }
        }
    }
}
