use dioxus::prelude::*;

use crate::api_state::ApiState;
use crate::components::AuthShell;

/// Fluxo de recuperação de senha em duas etapas, na mesma tela: primeiro
/// pede o e-mail (sempre responde com a mesma mensagem neutra, exista ou
/// não a conta — ver `IdentityService.start_password_reset` no backend),
/// depois pede o código recebido e a nova senha.
///
/// Não há servidor de e-mail real neste projeto (MVP/dev). Em
/// `ENVIRONMENT=development`, o backend devolve o código também na resposta
/// da própria chamada (`dev_token`), e usamos isso aqui só para não exigir
/// um cliente de e-mail só para testar o fluxo de ponta a ponta — em
/// produção esse campo nunca vem preenchido e o usuário precisa copiar o
/// código do e-mail de verdade.
#[component]
pub fn PasswordResetPage(on_done: EventHandler<()>, on_back: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut email = use_signal(String::new);
    let mut token = use_signal(String::new);
    let mut new_password = use_signal(String::new);
    let mut confirm_password = use_signal(String::new);
    let mut requested = use_signal(|| false);
    let mut info = use_signal(|| None::<String>);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);
    let mut done = use_signal(|| false);

    let has_min_length = new_password().len() >= 8;
    let has_uppercase = new_password().chars().any(|c| c.is_ascii_uppercase());
    let has_digit = new_password().chars().any(|c| c.is_ascii_digit());
    let has_special = new_password().chars().any(|c| !c.is_ascii_alphanumeric());
    let passwords_match = !new_password().is_empty() && new_password() == confirm_password();
    let can_confirm = has_min_length && has_uppercase && has_digit && has_special && passwords_match
        && !token().trim().is_empty();

    let request_reset = move |_| {
        let api = api.clone();
        let email_value = email();
        spawn(async move {
            is_loading.set(true);
            error.set(None);
            match api.start_password_reset(&email_value).await {
                Ok(response) => {
                    requested.set(true);
                    if let Some(dev_token) = response.dev_token {
                        token.set(dev_token);
                        info.set(Some(
                            "Modo de desenvolvimento: código preenchido automaticamente abaixo."
                                .to_string(),
                        ));
                    } else {
                        info.set(Some(response.message));
                    }
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    let confirm_reset = move |_| {
        let api = api.clone();
        let token_value = token();
        let password_value = new_password();
        spawn(async move {
            is_loading.set(true);
            error.set(None);
            match api.confirm_password_reset(&token_value, &password_value).await {
                Ok(()) => done.set(true),
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    if done() {
        return rsx! {
            AuthShell {
                h2 { class: "auth-heading", "Senha redefinida" }
                p { class: "auth-subtext",
                    "Sua senha foi alterada e todas as sessões abertas foram encerradas por segurança. Faça login novamente."
                }
                button { class: "btn-primary", onclick: move |_| on_done.call(()), "Ir para o login" }
            }
        };
    }

    rsx! {
        AuthShell {
            h2 { class: "auth-heading", "Redefinir senha" }
            p { class: "auth-subtext",
                "Informe seu e-mail. Se ele existir, enviaremos um código para você definir uma nova senha."
            }

            div { class: "input-group",
                label { r#for: "reset-email", class: "visually-hidden", "E-mail" }
                input {
                    id: "reset-email",
                    r#type: "email",
                    placeholder: "E-mail",
                    value: "{email}",
                    disabled: requested(),
                    oninput: move |event| email.set(event.value()),
                }
            }

            if !requested() {
                button {
                    class: "btn-primary",
                    disabled: is_loading() || email().trim().is_empty(),
                    onclick: request_reset,
                    "Enviar código",
                }
            }

            if let Some(message) = info() {
                p { class: "hint", "{message}" }
            }

            if requested() {
                div { class: "input-group",
                    label { r#for: "reset-token", class: "visually-hidden", "Código recebido" }
                    input {
                        id: "reset-token",
                        placeholder: "Código recebido por e-mail",
                        value: "{token}",
                        oninput: move |event| token.set(event.value()),
                    }
                }
                div { class: "input-group",
                    label { r#for: "reset-new-password", class: "visually-hidden", "Nova senha" }
                    input {
                        id: "reset-new-password",
                        r#type: "password",
                        placeholder: "Nova senha",
                        value: "{new_password}",
                        oninput: move |event| new_password.set(event.value()),
                    }
                }
                div { class: "input-group",
                    label { r#for: "reset-confirm-password", class: "visually-hidden", "Confirmar nova senha" }
                    input {
                        id: "reset-confirm-password",
                        r#type: "password",
                        placeholder: "Confirmar nova senha",
                        value: "{confirm_password}",
                        oninput: move |event| confirm_password.set(event.value()),
                    }
                }
                if !confirm_password().is_empty() && !passwords_match {
                    p { class: "error", "As senhas não coincidem." }
                }
                div { class: "password-checklist",
                    p { class: if has_min_length { "requirement satisfied" } else { "requirement" }, "Pelo menos 8 caracteres" }
                    p { class: if has_uppercase { "requirement satisfied" } else { "requirement" }, "Uma letra maiúscula" }
                    p { class: if has_digit { "requirement satisfied" } else { "requirement" }, "Um número" }
                    p { class: if has_special { "requirement satisfied" } else { "requirement" }, "Um caractere especial" }
                }
                button {
                    class: "btn-primary",
                    disabled: !can_confirm || is_loading(),
                    onclick: confirm_reset,
                    "Definir nova senha",
                }
            }

            if let Some(message) = error() {
                p { class: "error", "{message}" }
            }

            p { class: "switch-line",
                button { class: "switch-link", onclick: move |_| on_back.call(()), "Voltar ao login" }
            }
        }
    }
}
