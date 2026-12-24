use app_core::types::{ChangePasswordRequest, UpdateProfileRequest};
use dioxus::prelude::*;

use crate::api_state::ApiState;

#[component]
pub fn SecurityPage() -> Element {
    let api = use_context::<ApiState>();
    let mfa_enabled = api.current_user.read().as_ref().map(|user| user.mfa_enabled).unwrap_or(false);
    // A9: ao confirmar o cadastro de MFA, `current_user.mfa_enabled` já
    // virou true nesse mesmo instante (ver ConfirmMfaForm) — sem este
    // estado, a tela trocaria direto para `DisableMfaForm` e os códigos de
    // recuperação, que só existem em texto puro nesta resposta, seriam
    // perdidos para sempre sem o usuário sequer vê-los.
    let mut recovery_codes_to_show = use_signal(|| None::<Vec<String>>);

    rsx! {
        div { class: "page",
            h2 { "Segurança" }
            // U14: antes não havia NENHUM jeito de trocar nome ou senha
            // estando logado — só no cadastro (nome) ou via "esqueci minha
            // senha" (senha).
            h3 { "Perfil" }
            ProfileForm {}
            ChangePasswordForm {}
            h3 { "Autenticação em duas etapas (TOTP)" }
            if let Some(codes) = recovery_codes_to_show() {
                RecoveryCodesCard { codes, on_acknowledge: move |_| recovery_codes_to_show.set(None) }
            } else if mfa_enabled {
                DisableMfaForm {}
            } else {
                EnrollMfaFlow { on_confirmed: move |codes| recovery_codes_to_show.set(Some(codes)) }
            }
            h3 { "Sessões" }
            LogoutAllDevicesCard {}
            h3 { "Meus dados" }
            ExportDataCard {}
            DeleteAccountCard { mfa_enabled }
        }
    }
}

#[component]
fn ProfileForm() -> Element {
    let mut api = use_context::<ApiState>();
    let current_name = api.current_user.read().as_ref().and_then(|user| user.name.clone()).unwrap_or_default();
    let mut name = use_signal(|| current_name);
    let mut error = use_signal(|| None::<String>);
    let mut saved = use_signal(|| false);
    let mut is_saving = use_signal(|| false);

    let submit = move |event: FormEvent| {
        event.prevent_default();
        if is_saving() {
            return;
        }
        let name_value = name();
        spawn(async move {
            is_saving.set(true);
            error.set(None);
            saved.set(false);
            match api.client().update_profile(&UpdateProfileRequest { name: name_value }).await {
                Ok(user) => {
                    api.current_user.set(Some(user));
                    saved.set(true);
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_saving.set(false);
        });
    };

    rsx! {
        div { class: "card",
            form { onsubmit: submit, class: "form-row",
                label { r#for: "profile-name", class: "visually-hidden", "Nome" }
                input {
                    id: "profile-name",
                    autocomplete: "name",
                    value: "{name}",
                    oninput: move |event| name.set(event.value()),
                }
                button { r#type: "submit", disabled: is_saving(), "Salvar nome" }
            }
            if saved() {
                p { class: "status-ok", "Nome atualizado." }
            }
            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}

#[component]
fn ChangePasswordForm() -> Element {
    let api = use_context::<ApiState>();
    let mut current_password = use_signal(String::new);
    let mut new_password = use_signal(String::new);
    let mut error = use_signal(|| None::<String>);
    let mut is_saving = use_signal(|| false);

    let submit = move |event: FormEvent| {
        event.prevent_default();
        if is_saving() {
            return;
        }
        let api = api.clone();
        let current_password_value = current_password();
        let new_password_value = new_password();
        spawn(async move {
            is_saving.set(true);
            error.set(None);
            let result = api
                .client()
                .change_password(&ChangePasswordRequest {
                    current_password: current_password_value,
                    new_password: new_password_value,
                })
                .await;
            match result {
                // U14: trocar a senha revoga todas as sessões no servidor
                // (mesma regra de "esqueci minha senha") — a sessão local
                // (com a senha antiga) já não vale mais, então desloga
                // direto em vez de deixar a próxima chamada falhar com 401
                // sem explicação.
                Ok(_) => api.logout(),
                Err(err) => {
                    error.set(Some(err.to_string()));
                    is_saving.set(false);
                }
            }
        });
    };

    rsx! {
        div { class: "card",
            form { onsubmit: submit, class: "form-row",
                label { r#for: "change-password-current", class: "visually-hidden", "Senha atual" }
                input {
                    id: "change-password-current",
                    r#type: "password",
                    placeholder: "Senha atual",
                    autocomplete: "current-password",
                    value: "{current_password}",
                    oninput: move |event| current_password.set(event.value()),
                }
                label { r#for: "change-password-new", class: "visually-hidden", "Nova senha" }
                input {
                    id: "change-password-new",
                    r#type: "password",
                    placeholder: "Nova senha",
                    autocomplete: "new-password",
                    value: "{new_password}",
                    oninput: move |event| new_password.set(event.value()),
                }
                button { r#type: "submit", disabled: is_saving(), "Trocar senha" }
            }
            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}

#[component]
fn EnrollMfaFlow(on_confirmed: EventHandler<Vec<String>>) -> Element {
    let api = use_context::<ApiState>();
    // Ativar o MFA agora exige a senha atual (B6): sem isso, qualquer
    // sessão (ex.: um bearer token vazado por XSS, sem a senha) conseguia
    // iniciar um enrollment novo e plantar um secret que a vítima acabaria
    // ativando sem saber. Por isso o fluxo pede a senha ANTES de chamar a
    // API, em vez de disparar o enrollment sozinho ao montar a tela.
    let mut password = use_signal(|| None::<String>);
    let mut password_input = use_signal(String::new);

    let enrollment = use_resource(move || {
        let api = api.clone();
        let pending_password = password();
        async move {
            match pending_password {
                Some(pw) => Some(api.start_mfa_enrollment(&pw).await),
                None => None,
            }
        }
    });

    if password().is_none() {
        return rsx! {
            div { class: "card",
                p { "Para ativar a autenticação em duas etapas, confirme sua senha atual:" }
                form {
                    onsubmit: move |event: FormEvent| {
                        event.prevent_default();
                        password.set(Some(password_input()));
                    },
                    class: "form-row",
                    label { r#for: "mfa-enroll-password", class: "visually-hidden", "Senha atual" }
                    input {
                        id: "mfa-enroll-password",
                        r#type: "password",
                        placeholder: "Senha atual",
                        autocomplete: "current-password",
                        value: "{password_input}",
                        oninput: move |event| password_input.set(event.value()),
                    }
                    button { r#type: "submit", disabled: password_input().is_empty(), "Continuar" }
                }
            }
        };
    }

    let enrollment_guard = enrollment.read();
    match &*enrollment_guard {
        None | Some(None) => rsx! { p { "Gerando o código de cadastro..." } },
        Some(Some(Err(err))) => rsx! {
            div { class: "card",
                p { class: "error", "Erro ao iniciar o cadastro de MFA: {err}" }
                button {
                    r#type: "button",
                    onclick: move |_| {
                        password.set(None);
                        password_input.set(String::new());
                    },
                    "Tentar de novo",
                }
            }
        },
        Some(Some(Ok(data))) => rsx! {
            ConfirmMfaForm {
                secret: data.secret.clone(),
                qr_code_data_uri: data.qr_code_data_uri.clone(),
                on_confirmed,
            }
        },
    }
}

#[component]
fn ConfirmMfaForm(secret: String, qr_code_data_uri: String, on_confirmed: EventHandler<Vec<String>>) -> Element {
    let api = use_context::<ApiState>();
    let mut code = use_signal(String::new);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    // Ao confirmar com sucesso, `ApiState::confirm_mfa_enrollment` já
    // atualiza `current_user.mfa_enabled` — mas quem decide trocar de tela
    // é o componente avô (SecurityPage), via `on_confirmed`, para poder
    // mostrar os códigos de recuperação antes de trocar para `DisableMfaForm`.
    let confirm = move |event: FormEvent| {
        event.prevent_default();
        let api = api.clone();
        let code_value = code();
        spawn(async move {
            is_loading.set(true);
            error.set(None);
            match api.confirm_mfa_enrollment(&code_value).await {
                Ok(recovery_codes) => on_confirmed.call(recovery_codes),
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    rsx! {
        div { class: "card",
            p { "1. Escaneie o QR code com seu app autenticador (Google Authenticator, Authy, etc.):" }
            img { class: "mfa-qr-code", src: "{qr_code_data_uri}", alt: "QR code de cadastro do MFA" }
            p { "Ou digite manualmente este código no app:" }
            p { class: "mfa-secret", "{secret}" }
            p { "2. Digite abaixo o código de 6 dígitos gerado pelo app para confirmar:" }
            form { onsubmit: confirm, class: "form-row",
                label { r#for: "mfa-confirm-code", class: "visually-hidden", "Código de 6 dígitos" }
                input {
                    id: "mfa-confirm-code",
                    r#type: "text",
                    placeholder: "Código de 6 dígitos",
                    autocomplete: "one-time-code",
                    maxlength: "6",
                    value: "{code}",
                    oninput: move |event| code.set(event.value()),
                }
                button { r#type: "submit", disabled: is_loading(), "Confirmar e ativar" }
            }
            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}

#[component]
fn RecoveryCodesCard(codes: Vec<String>, on_acknowledge: EventHandler<()>) -> Element {
    let mut acknowledged = use_signal(|| false);

    rsx! {
        div { class: "card",
            p { class: "status-ok", "Autenticação em duas etapas foi ativada com sucesso." }
            p { class: "error",
                "Guarde estes 10 códigos de recuperação em um lugar seguro agora — eles só são exibidos \
                esta única vez. Cada um pode ser usado UMA vez para entrar caso você perca o acesso ao \
                seu app autenticador (celular perdido, roubado ou formatado)."
            }
            ul { class: "mfa-recovery-codes",
                for code in codes.iter() {
                    li { key: "{code}", "{code}" }
                }
            }
            div { class: "form-row",
                label {
                    input {
                        r#type: "checkbox",
                        checked: "{acknowledged}",
                        onchange: move |event| acknowledged.set(event.checked()),
                    }
                    " Já anotei meus códigos de recuperação em um lugar seguro."
                }
            }
            button {
                r#type: "button",
                disabled: !acknowledged(),
                onclick: move |_| on_acknowledge.call(()),
                "Continuar",
            }
        }
    }
}

#[component]
fn DisableMfaForm() -> Element {
    let api = use_context::<ApiState>();
    let mut code = use_signal(String::new);
    let mut password = use_signal(String::new);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    // Mesma observação de `ConfirmMfaForm`: sucesso aqui troca o componente
    // pai para `EnrollMfaFlow` no mesmo ciclo, então não há um estado
    // "desativado" visível a mostrar aqui. A senha atual agora também é
    // exigida (B6): sem ela, uma sessão roubada que conseguisse calcular
    // um código TOTP válido (ex.: a partir de um secret recém-plantado)
    // conseguia desativar a proteção da conta sozinha.
    let submit = move |event: FormEvent| {
        event.prevent_default();
        let api = api.clone();
        let code_value = code();
        let password_value = password();
        spawn(async move {
            is_loading.set(true);
            error.set(None);
            if let Err(err) = api.disable_mfa(&code_value, &password_value).await {
                error.set(Some(err.to_string()));
            }
            is_loading.set(false);
        });
    };

    rsx! {
        div { class: "card",
            p { class: "status-ok", "Autenticação em duas etapas está ativada nesta conta." }
            p { "Para desativar, confirme sua senha atual e o código do seu app autenticador:" }
            form { onsubmit: submit, class: "form-row",
                label { r#for: "mfa-disable-password", class: "visually-hidden", "Senha atual" }
                input {
                    id: "mfa-disable-password",
                    r#type: "password",
                    placeholder: "Senha atual",
                    autocomplete: "current-password",
                    value: "{password}",
                    oninput: move |event| password.set(event.value()),
                }
                label { r#for: "mfa-disable-code", class: "visually-hidden", "Código de 6 dígitos" }
                input {
                    id: "mfa-disable-code",
                    r#type: "text",
                    placeholder: "Código de 6 dígitos",
                    autocomplete: "one-time-code",
                    maxlength: "6",
                    value: "{code}",
                    oninput: move |event| code.set(event.value()),
                }
                button { r#type: "submit", disabled: is_loading(), "Desativar" }
            }
            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}

#[component]
fn ExportDataCard() -> Element {
    let api = use_context::<ApiState>();
    let mut export = use_signal(|| None::<Result<String, String>>);
    let mut is_loading = use_signal(|| false);

    // B13 (portabilidade — ver docs/LGPD.md seção 4): mostra o JSON bruto
    // numa área de texto selecionável em vez de forçar um "salvar arquivo"
    // nativo, que varia entre web/desktop/mobile — o usuário copia e salva
    // onde quiser, funcionando igual nos três.
    let request_export = move |_| {
        let api = api.clone();
        spawn(async move {
            is_loading.set(true);
            export.set(None);
            let result = api
                .export_my_data()
                .await
                .map(|value| serde_json::to_string_pretty(&value).unwrap_or_default())
                .map_err(|err| err.to_string());
            export.set(Some(result));
            is_loading.set(false);
        });
    };

    rsx! {
        div { class: "card",
            p { "Exporte uma cópia estruturada (JSON) de todos os seus dados: contas, transações, cartões, dívidas, metas e mais." }
            button { r#type: "button", disabled: is_loading(), onclick: request_export,
                if is_loading() { "Gerando..." } else { "Exportar meus dados" },
            }
            {match &*export.read() {
                None => rsx! {},
                Some(Err(message)) => rsx! { p { class: "error", "Não foi possível exportar: {message}" } },
                Some(Ok(json)) => rsx! {
                    div { class: "form-row",
                        label { r#for: "export-data-json", class: "visually-hidden", "Dados exportados (JSON)" }
                        textarea {
                            id: "export-data-json",
                            class: "export-data-textarea",
                            readonly: true,
                            value: "{json}",
                        }
                    }
                },
            }}
        }
    }
}

#[component]
fn DeleteAccountCard(mfa_enabled: bool) -> Element {
    let api = use_context::<ApiState>();
    let mut confirming = use_signal(|| false);
    let mut password = use_signal(String::new);
    let mut code = use_signal(String::new);
    let mut error = use_signal(|| None::<String>);
    let mut is_deleting = use_signal(|| false);

    // Irreversível (B13): apaga TODO dado do usuário no mesmo lançamento —
    // exige senha (e o código MFA, se ativado) pelo mesmo motivo de
    // disable_mfa, sem isso uma sessão roubada sozinha apagaria a conta da
    // vítima.
    let submit = move |_| {
        let api = api.clone();
        let password_value = password();
        let code_value = code();
        spawn(async move {
            is_deleting.set(true);
            error.set(None);
            let code_arg = if code_value.trim().is_empty() { None } else { Some(code_value) };
            if let Err(err) = api.delete_my_account(&password_value, code_arg).await {
                error.set(Some(err.to_string()));
            }
            is_deleting.set(false);
        });
    };

    if !confirming() {
        return rsx! {
            div { class: "card",
                p { class: "error", "Excluir sua conta apaga permanentemente todos os seus dados e não pode ser desfeito." }
                button {
                    r#type: "button",
                    class: "link error",
                    onclick: move |_| confirming.set(true),
                    "Excluir conta",
                }
            }
        };
    }

    rsx! {
        div { class: "card",
            p { class: "error", "Tem certeza? Isso apaga permanentemente sua conta e todos os seus dados — essa ação não pode ser desfeita." }
            div { class: "form-row",
                label { r#for: "delete-account-password", class: "visually-hidden", "Senha atual" }
                input {
                    id: "delete-account-password",
                    r#type: "password",
                    placeholder: "Senha atual",
                    autocomplete: "current-password",
                    value: "{password}",
                    oninput: move |event| password.set(event.value()),
                }
                if mfa_enabled {
                    label { r#for: "delete-account-code", class: "visually-hidden", "Código de 6 dígitos" }
                    input {
                        id: "delete-account-code",
                        r#type: "text",
                        placeholder: "Código de 6 dígitos",
                        maxlength: "6",
                        value: "{code}",
                        oninput: move |event| code.set(event.value()),
                    }
                }
                button {
                    r#type: "button",
                    class: "link error",
                    disabled: is_deleting() || password().is_empty(),
                    onclick: submit,
                    if is_deleting() { "Excluindo..." } else { "Confirmar exclusão definitiva" },
                }
                button {
                    r#type: "button",
                    class: "link",
                    disabled: is_deleting(),
                    onclick: move |_| confirming.set(false),
                    "Voltar",
                }
            }
            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}

#[component]
fn LogoutAllDevicesCard() -> Element {
    let api = use_context::<ApiState>();
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    // A8: revoga TODAS as sessões ativas (não só a atual) — útil se o
    // token salvo em localStorage puder ter vazado (ex.: suspeita de XSS).
    let submit = move |_| {
        if is_loading() {
            return;
        }
        is_loading.set(true);
        let api = api;
        spawn(async move {
            error.set(None);
            if let Err(err) = api.logout_all_devices().await {
                error.set(Some(err.to_string()));
            }
            is_loading.set(false);
        });
    };

    rsx! {
        div { class: "card",
            p { "Encerra sua sessão em todos os dispositivos onde você estiver conectado (inclusive este)." }
            button { r#type: "button", disabled: is_loading(), onclick: submit, "Sair de todos os dispositivos" }
            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}
