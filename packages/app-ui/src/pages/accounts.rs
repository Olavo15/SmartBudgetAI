use app_core::types::{AccountCreateRequest, AccountResponse, AccountType, AccountUpdateRequest, NetWorthHistoryPoint};
use chrono::Datelike;
use dioxus::prelude::*;
use rust_decimal::Decimal;

use crate::api_state::ApiState;
use crate::date_fmt::month_short_pt;
use crate::money::{format_brl, parse_brl};

fn account_kind_label(kind: AccountType) -> &'static str {
    match kind {
        AccountType::Asset => "Ativo",
        AccountType::Liability => "Passivo",
        AccountType::Equity => "Patrimônio",
        AccountType::Income => "Receita",
        AccountType::Expense => "Despesa",
    }
}

fn initials(name: &str) -> String {
    name.split_whitespace()
        .take(2)
        .filter_map(|w| w.chars().next())
        .collect::<String>()
        .to_uppercase()
}

#[component]
pub fn AccountsPage() -> Element {
    let api = use_context::<ApiState>();
    let mut refresh = use_signal(|| 0u32);

    let accounts = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().list_accounts().await }
    });
    let history = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().net_worth_history(6).await }
    });
    let dashboard = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().dashboard().await }
    });

    rsx! {
        div { class: "page",
            h2 { "Contas e patrimônio" }
            p { class: "hint", "Saldos calculados pelo razão contábil." }

            {match &*history.read() {
                Some(Ok(points)) => rsx! { NetWorthTrend { points: points.clone() } },
                _ => rsx! {},
            }}

            {match &*dashboard.read() {
                Some(Ok(data)) => rsx! {
                    div { class: "summary-cards",
                        div { class: "card",
                            p { class: "card-label", "Ativos" }
                            p { class: "amount positive", "R$ {format_brl(data.net_worth.asset)}" }
                        }
                        div { class: "card",
                            p { class: "card-label", "Passivos" }
                            p { class: "amount negative", "R$ {format_brl(data.net_worth.liability)}" }
                        }
                    }
                },
                _ => rsx! {},
            }}

            h3 { "Contas" }
            {match &*accounts.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro ao carregar: {err}" } },
                Some(Ok(list)) => rsx! {
                    AccountsGrid { accounts: list.clone(), on_changed: move |_| refresh.set(refresh() + 1) }
                },
            }}

            h3 { "Nova conta" }
            NewAccountForm { on_created: move |_| refresh.set(refresh() + 1) }
        }
    }
}

#[component]
fn NetWorthTrend(points: Vec<NetWorthHistoryPoint>) -> Element {
    let max_amount = points
        .iter()
        .map(|p| p.net_worth.max(Decimal::ZERO))
        .fold(Decimal::ZERO, |acc, v| if v > acc { v } else { acc });

    let delta = if points.len() >= 2 {
        Some(points[points.len() - 1].net_worth - points[points.len() - 2].net_worth)
    } else {
        None
    };

    rsx! {
        div { class: "card",
            p { class: "card-label", "Patrimônio líquido" }
            p { class: "amount", "R$ {format_brl(points.last().map(|p| p.net_worth).unwrap_or_default())}" }
            if let Some(delta_value) = delta {
                p { class: if delta_value >= Decimal::ZERO { "hint positive" } else { "hint negative" },
                    {format!("{}{} no mês", if delta_value >= Decimal::ZERO { "+ R$ " } else { "- R$ " }, format_brl(delta_value.abs()))}
                }
            }
            div { class: "cashflow-chart small",
                for point in points.iter() {
                    div { class: "cashflow-bar-wrap",
                        div {
                            class: "cashflow-bar",
                            style: "height: {bar_height(point.net_worth, max_amount)}%; min-height: {bar_min_height_px(point.net_worth)}px",
                            title: "R$ {format_brl(point.net_worth)}",
                        }
                        span { class: "cashflow-amount", "R$ {format_brl(point.net_worth)}" }
                        span { class: "cashflow-label", "{month_short_pt(point.month.month())}" }
                    }
                }
            }
            // U12: alternativa textual equivalente ao gráfico, para leitor
            // de tela.
            table { class: "visually-hidden",
                caption { "Patrimônio líquido por mês, em formato de tabela" }
                thead { tr { th { "Mês" } th { "Patrimônio líquido" } } }
                tbody {
                    for point in points.iter() {
                        tr {
                            td { "{month_short_pt(point.month.month())}/{point.month.year()}" }
                            td { "R$ {format_brl(point.net_worth)}" }
                        }
                    }
                }
            }
        }
    }
}

fn bar_height(amount: Decimal, max_amount: Decimal) -> i64 {
    use rust_decimal::prelude::ToPrimitive;
    // U12: patrimônio zero (ou negativo) não mostra barra nenhuma, em vez
    // de uma altura mínima fixa como se houvesse valor positivo.
    if amount <= Decimal::ZERO || max_amount <= Decimal::ZERO {
        return 0;
    }
    ((amount / max_amount) * Decimal::from(100)).round().to_i64().unwrap_or(2).max(2)
}

fn bar_min_height_px(amount: Decimal) -> i64 {
    if amount <= Decimal::ZERO {
        0
    } else {
        4
    }
}

#[component]
fn AccountsGrid(accounts: Vec<AccountResponse>, on_changed: EventHandler<()>) -> Element {
    if accounts.is_empty() {
        return rsx! { p { "Nenhuma conta cadastrada." } };
    }

    rsx! {
        div { class: "accounts-grid",
            for account in accounts.iter() {
                AccountCard { key: "{account.id}", account: account.clone(), on_changed }
            }
        }
    }
}

#[component]
fn AccountCard(account: AccountResponse, on_changed: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let account_id = account.id;
    // A16: `GET /accounts` já traz o saldo de cada conta (uma única
    // consulta agregada no backend) — antes, N contas significavam N
    // requisições HTTP só para montar esta lista.
    let balance = account.balance;

    let mut is_editing = use_signal(|| false);
    let mut name_draft = use_signal(|| account.name.clone());
    let mut confirming_delete = use_signal(|| false);
    let mut error = use_signal(|| None::<String>);
    let mut is_saving = use_signal(|| false);

    let save_name = {
        let account = account.clone();
        move |event: FormEvent| {
            event.prevent_default();
            let api = api.clone();
            let new_name = name_draft();
            let account_id = account.id;
            spawn(async move {
                is_saving.set(true);
                error.set(None);
                let payload = AccountUpdateRequest { name: Some(new_name), is_active: None };
                match api.update_account(account_id, &payload).await {
                    Ok(()) => {
                        is_editing.set(false);
                        on_changed.call(());
                    }
                    Err(err) => error.set(Some(err.to_string())),
                }
                is_saving.set(false);
            });
        }
    };

    let toggle_active = {
        let account = account.clone();
        move |_| {
            if is_saving() {
                return;
            }
            let api = api.clone();
            let account_id = account.id;
            let next_active = !account.is_active;
            spawn(async move {
                is_saving.set(true);
                error.set(None);
                let payload = AccountUpdateRequest { name: None, is_active: Some(next_active) };
                match api.update_account(account_id, &payload).await {
                    Ok(()) => on_changed.call(()),
                    Err(err) => error.set(Some(err.to_string())),
                }
                is_saving.set(false);
            });
        }
    };

    let delete_account = move |_| {
        if is_saving() {
            return;
        }
        let api = api.clone();
        spawn(async move {
            is_saving.set(true);
            error.set(None);
            match api.delete_account(account_id).await {
                Ok(()) => on_changed.call(()),
                Err(err) => {
                    confirming_delete.set(false);
                    error.set(Some(err.to_string()));
                }
            }
            is_saving.set(false);
        });
    };

    rsx! {
        div { class: if account.is_active { "card account-card" } else { "card account-card archived" },
            div { class: "account-card-header",
                span { class: "account-avatar", "{initials(&account.name)}" }
                div {
                    if is_editing() {
                        form { onsubmit: save_name, class: "form-row",
                            label { r#for: "account-name-{account.id}", class: "visually-hidden", "Nome da conta" }
                            input {
                                id: "account-name-{account.id}",
                                value: "{name_draft}",
                                oninput: move |event| name_draft.set(event.value()),
                            }
                            button { r#type: "submit", disabled: is_saving(), "Salvar" }
                            button {
                                r#type: "button",
                                onclick: move |_| {
                                    name_draft.set(account.name.clone());
                                    is_editing.set(false);
                                },
                                "Cancelar",
                            }
                        }
                    } else {
                        strong { "{account.name}" }
                    }
                    p { class: "hint",
                        "{account_kind_label(account.kind)} · {account.currency}"
                        if !account.is_active { " · Arquivada" }
                    }
                }
            }
            p {
                class: if balance < Decimal::ZERO { "amount negative" } else { "amount" },
                "R$ {format_brl(balance)}"
            }

            if !is_editing() {
                div { class: "account-card-actions",
                    button { disabled: is_saving(), onclick: move |_| is_editing.set(true), "Editar nome" }
                    button { disabled: is_saving(), onclick: toggle_active,
                        if account.is_active { "Arquivar" } else { "Reativar" }
                    }
                    if confirming_delete() {
                        span { class: "hint", "Excluir esta conta? " }
                        button { class: "error", disabled: is_saving(), onclick: delete_account, "Confirmar exclusão" }
                        button { disabled: is_saving(), onclick: move |_| confirming_delete.set(false), "Voltar" }
                    } else {
                        button { disabled: is_saving(), onclick: move |_| confirming_delete.set(true), "Excluir" }
                    }
                }
            }

            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}

/// B10 (ponto 4): "Ativo"/"Passivo" são termos contábeis que ninguém sem
/// formação na área usaria para descrever a própria conta. O rótulo amigável
/// escolhido aqui ainda mapeia para o mesmo `AccountType` por baixo (o
/// backend não ganhou um subtipo novo) — é só uma tradução de vocabulário.
/// Contas de patrimônio/receita/despesa (uso contábil interno, ver
/// IdentityService._bootstrap_default_ledger) ficaram de fora de propósito:
/// o usuário não deveria precisar criar uma manualmente.
const FRIENDLY_ACCOUNT_KINDS: [(&str, &str, AccountType); 4] = [
    ("checking", "Conta corrente", AccountType::Asset),
    ("savings", "Poupança", AccountType::Asset),
    ("cash", "Dinheiro", AccountType::Asset),
    ("loan", "Empréstimo", AccountType::Liability),
];

#[component]
fn NewAccountForm(on_created: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut name = use_signal(String::new);
    let mut friendly_kind = use_signal(|| "checking".to_string());
    let mut initial_balance = use_signal(String::new);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    // A18: liga `is_loading` antes do `spawn` — um duplo clique em
    // "Adicionar" não pode criar duas contas iguais.
    let submit = move |event: FormEvent| {
        event.prevent_default();
        if is_loading() {
            return;
        }
        is_loading.set(true);
        let api = api.clone();
        let name_value = name();
        let friendly_kind_value = friendly_kind();
        let initial_balance_value = initial_balance();
        spawn(async move {
            error.set(None);
            let kind_value = FRIENDLY_ACCOUNT_KINDS
                .iter()
                .find(|(tag, _, _)| *tag == friendly_kind_value)
                .map(|(_, _, account_type)| *account_type)
                .unwrap_or(AccountType::Asset);
            let parsed_initial_balance = if initial_balance_value.trim().is_empty() {
                None
            } else {
                match parse_brl(&initial_balance_value) {
                    Some(value) => Some(value),
                    None => {
                        error.set(Some("Valor inicial inválido.".to_string()));
                        is_loading.set(false);
                        return;
                    }
                }
            };
            let payload = AccountCreateRequest {
                name: name_value,
                kind: kind_value,
                currency: "BRL".to_string(),
                initial_balance: parsed_initial_balance,
            };
            match api.client().create_account(&payload).await {
                Ok(_) => {
                    name.set(String::new());
                    initial_balance.set(String::new());
                    on_created.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    rsx! {
        form { onsubmit: submit, class: "form-row",
            label { r#for: "new-account-name", class: "visually-hidden", "Nome da conta" }
            input {
                id: "new-account-name",
                placeholder: "Nome da conta",
                value: "{name}",
                oninput: move |event| name.set(event.value()),
            }
            label { r#for: "new-account-kind", class: "visually-hidden", "Tipo de conta" }
            select {
                id: "new-account-kind",
                onchange: move |event| friendly_kind.set(event.value()),
                for (tag, label, _) in FRIENDLY_ACCOUNT_KINDS.iter() {
                    option { value: "{tag}", "{label}" }
                }
            }
            label { r#for: "new-account-initial-balance", class: "visually-hidden", "Quanto você tem hoje?" }
            input {
                id: "new-account-initial-balance",
                inputmode: "decimal",
                placeholder: "Quanto você tem hoje?",
                value: "{initial_balance}",
                oninput: move |event| initial_balance.set(event.value()),
            }
            if let Some(parsed) = parse_brl(&initial_balance()) {
                span { class: "field-hint", "= R$ {format_brl(parsed)}" }
            }
            button { r#type: "submit", disabled: is_loading(), "Adicionar" }
        }
        if let Some(message) = error() {
            p { class: "error", role: "alert", "{message}" }
        }
    }
}
