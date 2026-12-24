use app_core::types::{
    NotificationKind, NotificationPreferenceResponse, NotificationPreferenceUpdateRequest, NotificationResponse,
};
use dioxus::prelude::*;

use crate::api_state::ApiState;
use crate::money::{format_brl, parse_brl};

fn kind_tone(kind: NotificationKind) -> &'static str {
    match kind {
        NotificationKind::Overdue | NotificationKind::NegativeBalanceRisk => "negative",
        NotificationKind::BudgetOver | NotificationKind::SpendingTrendUp | NotificationKind::GoalOffTrack => {
            "warning"
        }
        NotificationKind::BudgetNear => "neutral",
        NotificationKind::DueSoon => "neutral",
        NotificationKind::MonthClosed => "positive",
    }
}

#[component]
pub fn NotificationsPage() -> Element {
    let api = use_context::<ApiState>();
    let mut refresh = use_signal(|| 0u32);

    let notifications = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().list_notifications().await }
    });

    rsx! {
        div { class: "page",
            h2 { "Alertas" }

            h3 { "Preferências" }
            PreferencesForm {}

            h3 { "Seus alertas" }
            {match &*notifications.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro ao carregar: {err}" } },
                Some(Ok(list)) => rsx! {
                    NotificationsList {
                        notifications: list.clone(),
                        on_read: move |_| refresh.set(refresh() + 1),
                    }
                },
            }}
        }
    }
}

#[component]
fn NotificationsList(notifications: Vec<NotificationResponse>, on_read: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut error = use_signal(|| None::<String>);

    if notifications.is_empty() {
        return rsx! { p { "Nenhum alerta por aqui." } };
    }

    rsx! {
        if let Some(message) = error() {
            p { class: "error", role: "alert", "{message}" }
        }
        div { class: "goals-list",
            for notification in notifications.iter() {
                div {
                    key: "{notification.id}",
                    class: format!("highlight-card {}", kind_tone(notification.kind)),
                    strong { "{notification.title}" }
                    p { "{notification.message}" }
                    if !notification.is_read {
                        button {
                            class: "link-button",
                            r#type: "button",
                            onclick: {
                                let notification_id = notification.id;
                                let api = api.clone();
                                move |_| {
                                    let api = api.clone();
                                    spawn(async move {
                                        error.set(None);
                                        match api.client().mark_notification_read(notification_id).await {
                                            Ok(_) => on_read.call(()),
                                            Err(err) => error.set(Some(err.to_string())),
                                        }
                                    });
                                }
                            },
                            "Marcar como lido",
                        }
                    } else {
                        span { class: "status-ok", "Lido" }
                    }
                }
            }
        }
    }
}

#[component]
fn PreferencesForm() -> Element {
    let api = use_context::<ApiState>();
    let mut refresh = use_signal(|| 0u32);

    let preferences = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().get_notification_preferences().await }
    });

    // `PreferencesFields` é um componente à parte (em vez de inlinear os
    // hooks aqui dentro do `match`): hooks (`use_signal`) só podem ser
    // chamados em ordem fixa a cada render — declará-los dentro de um braço
    // condicional do `match` (só existem quando `Some(Ok(_))`) quebra essa
    // premissa do Dioxus assim que o resource variar entre `Ok`/`Err` entre
    // re-renders (ex.: uma falha de rede transitória ao salvar e tentar de
    // novo). Isolando num componente próprio, cada montagem/desmontagem tem
    // seu próprio ciclo de vida de hooks, sempre consistente.
    let preferences_guard = preferences.read();
    match &*preferences_guard {
        None => rsx! { p { "Carregando..." } },
        Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
        Some(Ok(preference)) => rsx! {
            PreferencesFields {
                preference: preference.clone(),
                on_saved: move |_| refresh.set(refresh() + 1),
            }
        },
    }
}

fn parse_required_i32(value: &str, field: &str, mut error: Signal<Option<String>>) -> Option<i32> {
    match value.parse::<i32>() {
        Ok(v) => Some(v),
        Err(_) => {
            error.set(Some(format!("Valor inválido em \"{field}\".")));
            None
        }
    }
}

// Campo opcional: string vazia significa "sem horário silencioso" (None
// válido). Qualquer outro valor que não faça parse é erro do usuário, não
// "sem alteração" — diferente de simplesmente descartar com `.ok()`, que
// mandava `null` pro backend sem avisar que o valor digitado foi ignorado.
fn parse_optional_i32(value: &str, field: &str, mut error: Signal<Option<String>>) -> Result<Option<i32>, ()> {
    if value.trim().is_empty() {
        return Ok(None);
    }
    match value.parse::<i32>() {
        Ok(v) => Ok(Some(v)),
        Err(_) => {
            error.set(Some(format!("Valor inválido em \"{field}\".")));
            Err(())
        }
    }
}

#[component]
fn PreferencesFields(preference: NotificationPreferenceResponse, on_saved: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut saved = use_signal(|| false);
    let mut due_soon_horizon_days = use_signal(|| preference.due_soon_horizon_days.to_string());
    let mut negative_balance_threshold = use_signal(|| preference.negative_balance_threshold.to_string());
    let mut enabled = use_signal(|| preference.enabled);
    let mut weekly_enabled = use_signal(|| preference.weekly_enabled);
    let mut monthly_enabled = use_signal(|| preference.monthly_enabled);
    let mut max_alerts_per_day = use_signal(|| preference.max_alerts_per_day.to_string());
    let mut quiet_hours_start =
        use_signal(|| preference.quiet_hours_start.map(|h| h.to_string()).unwrap_or_default());
    let mut quiet_hours_end =
        use_signal(|| preference.quiet_hours_end.map(|h| h.to_string()).unwrap_or_default());
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    let save = move |event: FormEvent| {
        event.prevent_default();
        let api = api.clone();
        let due_soon_value = due_soon_horizon_days();
        let threshold_value = negative_balance_threshold();
        let max_value = max_alerts_per_day();
        let quiet_start_value = quiet_hours_start();
        let quiet_end_value = quiet_hours_end();
        spawn(async move {
            error.set(None);
            saved.set(false);

            let Some(due_soon_days) =
                parse_required_i32(&due_soon_value, "Avisar com quantos dias de antecedência", error)
            else {
                return;
            };
            let Some(negative_threshold) = parse_brl(&threshold_value) else {
                error.set(Some("Valor inválido em \"Limite de saldo negativo\".".to_string()));
                return;
            };
            let Some(max_alerts) = parse_required_i32(&max_value, "Máximo de alertas por dia", error) else {
                return;
            };
            let Ok(quiet_start) = parse_optional_i32(&quiet_start_value, "Horário silencioso — início", error)
            else {
                return;
            };
            let Ok(quiet_end) = parse_optional_i32(&quiet_end_value, "Horário silencioso — fim", error) else {
                return;
            };

            is_loading.set(true);
            let payload = NotificationPreferenceUpdateRequest {
                due_soon_horizon_days: Some(due_soon_days),
                negative_balance_threshold: Some(negative_threshold),
                enabled: Some(enabled()),
                weekly_enabled: Some(weekly_enabled()),
                monthly_enabled: Some(monthly_enabled()),
                max_alerts_per_day: Some(max_alerts),
                quiet_hours_start: quiet_start,
                quiet_hours_end: quiet_end,
            };
            match api.client().update_notification_preferences(&payload).await {
                Ok(_) => {
                    saved.set(true);
                    on_saved.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    rsx! {
                div { class: "card",
                    form { onsubmit: save,
                    div { class: "form-row",
                        label {
                            input {
                                r#type: "checkbox",
                                checked: enabled(),
                                onchange: move |event| enabled.set(event.checked()),
                            }
                            " Alertas diários (vencimentos, atrasos, saldo negativo)"
                        }
                    }
                    div { class: "form-row",
                        label {
                            input {
                                r#type: "checkbox",
                                checked: weekly_enabled(),
                                onchange: move |event| weekly_enabled.set(event.checked()),
                            }
                            " Alertas semanais (hábitos e orçamento)"
                        }
                    }
                    div { class: "form-row",
                        label {
                            input {
                                r#type: "checkbox",
                                checked: monthly_enabled(),
                                onchange: move |event| monthly_enabled.set(event.checked()),
                            }
                            " Alertas mensais (fechamento e metas)"
                        }
                    }
                    div { class: "form-row",
                        label { r#for: "pref-due-soon", "Avisar com quantos dias de antecedência:" }
                        input {
                            id: "pref-due-soon",
                            value: "{due_soon_horizon_days}",
                            oninput: move |event| due_soon_horizon_days.set(event.value()),
                        }
                    }
                    div { class: "form-row",
                        label { r#for: "pref-negative-threshold", "Limite de saldo negativo (R$):" }
                        input {
                            id: "pref-negative-threshold",
                            inputmode: "decimal",
                            value: "{negative_balance_threshold}",
                            oninput: move |event| negative_balance_threshold.set(event.value()),
                        }
                        if let Some(parsed) = parse_brl(&negative_balance_threshold()) {
                            span { class: "field-hint", "= R$ {format_brl(parsed)}" }
                        }
                    }
                    div { class: "form-row",
                        label { r#for: "pref-max-alerts", "Máximo de alertas por dia:" }
                        input {
                            id: "pref-max-alerts",
                            value: "{max_alerts_per_day}",
                            oninput: move |event| max_alerts_per_day.set(event.value()),
                        }
                    }
                    div { class: "form-row",
                        label { r#for: "pref-quiet-start", "Horário silencioso — início (0-23):" }
                        input {
                            id: "pref-quiet-start",
                            placeholder: "ex: 22",
                            value: "{quiet_hours_start}",
                            oninput: move |event| quiet_hours_start.set(event.value()),
                        }
                        label { r#for: "pref-quiet-end", "fim (0-23):" }
                        input {
                            id: "pref-quiet-end",
                            placeholder: "ex: 7",
                            value: "{quiet_hours_end}",
                            oninput: move |event| quiet_hours_end.set(event.value()),
                        }
                    }
                    button {
                        r#type: "submit",
                        disabled: is_loading(),
                        if is_loading() { "Salvando..." } else { "Salvar preferências" },
                    }
                    if saved() {
                        p { class: "status-ok", "Preferências salvas." }
                    }
                    if let Some(message) = error() {
                        p { class: "error", role: "alert", "{message}" }
                    }
                    }
                }
    }
}
