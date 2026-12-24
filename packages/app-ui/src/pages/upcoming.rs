use app_core::types::{
    AccountResponse, AccountType, AllocationRequest, DebtCreateRequest, DebtInstallmentResponse, DebtResponse,
    GenerateOccurrencesRequest, InstallmentStatus, ObligationCreateRequest, ObligationResponse, ObligationStatus,
    PaymentCreateRequest, PaymentTargetType, RecurrenceFrequency, RecurringRuleCreateRequest,
};
use chrono::{Datelike, Local, NaiveDate};
use dioxus::prelude::*;
use rust_decimal::Decimal;
use uuid::Uuid;

use crate::api_state::ApiState;
use crate::date_fmt::weekday_short_pt;
use crate::money::{format_brl, parse_brl};

fn accounts_of_kind(accounts: &[AccountResponse], kind: AccountType) -> Vec<AccountResponse> {
    accounts.iter().filter(|a| a.kind == kind).cloned().collect()
}

#[component]
pub fn UpcomingPage() -> Element {
    let api = use_context::<ApiState>();
    let mut refresh = use_signal(|| 0u32);

    let accounts = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().list_accounts().await }
    });
    let obligations = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().list_obligations().await }
    });
    let debts = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().list_debts().await }
    });
    // U9: "R$ X a pagar nos próximos 15 dias" precisa somar TUDO que vence
    // (obrigações, parcelas de dívida e faturas de cartão), não só
    // obrigações — reaproveita a mesma lista unificada do painel
    // (`DashboardResponse.upcoming`) em vez de recalcular um total parcial
    // aqui.
    let dashboard = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().dashboard().await }
    });
    let total_due_15_days = match &*dashboard.read() {
        Some(Ok(data)) => {
            let horizon = Local::now().date_naive() + chrono::Duration::days(15);
            data.upcoming.iter().filter(|item| item.due_date <= horizon).map(|item| item.amount).sum()
        }
        _ => Decimal::ZERO,
    };

    rsx! {
        div { class: "page",
            h2 { "Vencimentos e dívidas" }
            {match &*accounts.read() {
                None => rsx! { p { "Carregando contas..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro ao carregar contas: {err}" } },
                Some(Ok(account_list)) => {
                    let account_list = account_list.clone();
                    rsx! {
                        NewObligationForm {
                            accounts: account_list.clone(),
                            on_created: move |_| refresh.set(refresh() + 1),
                        }
                        {match &*obligations.read() {
                            None => rsx! { p { "Carregando..." } },
                            Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                            Some(Ok(list)) => rsx! {
                                ObligationsSection {
                                    obligations: list.clone(),
                                    accounts: account_list.clone(),
                                    total_due_15_days,
                                    on_changed: move |_| refresh.set(refresh() + 1),
                                }
                            },
                        }}
                        h3 { "Dívidas" }
                        NewDebtForm {
                            accounts: account_list.clone(),
                            on_created: move |_| refresh.set(refresh() + 1),
                        }
                        {match &*debts.read() {
                            None => rsx! { p { "Carregando..." } },
                            Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                            Some(Ok(list)) if list.is_empty() => rsx! { p { "Nenhuma dívida cadastrada." } },
                            Some(Ok(list)) => rsx! {
                                div { class: "goals-list",
                                    for debt in list.iter() {
                                        DebtCard {
                                            key: "{debt.id}",
                                            debt: debt.clone(),
                                            accounts: account_list.clone(),
                                            on_changed: move |_| refresh.set(refresh() + 1),
                                        }
                                    }
                                }
                            },
                        }}
                    }
                }
            }}
        }
    }
}

#[component]
fn NewObligationForm(accounts: Vec<AccountResponse>, on_created: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut name = use_signal(String::new);
    let mut amount = use_signal(String::new);
    let mut due_date = use_signal(|| Local::now().date_naive().to_string());
    let mut is_recurring = use_signal(|| false);
    let mut error = use_signal(|| None::<String>);
    let mut is_saving = use_signal(|| false);

    let expense_accounts = accounts_of_kind(&accounts, AccountType::Expense);
    let liability_accounts = accounts_of_kind(&accounts, AccountType::Liability);
    let mut expense_account_id = use_signal({
        let expense_accounts = expense_accounts.clone();
        move || expense_accounts.first().map(|a| a.id)
    });
    let mut liability_account_id = use_signal({
        let liability_accounts = liability_accounts.clone();
        move || liability_accounts.first().map(|a| a.id)
    });

    // A18: liga `is_saving` antes do `spawn` — um duplo clique não pode
    // disparar duas chamadas de criação antes da primeira sequer rodar.
    let submit = move |_| {
        if is_saving() {
            return;
        }
        let api = api.clone();
        let name_value = name();
        let amount_value = amount();
        let due_date_value = due_date();
        let recurring = is_recurring();
        let Some(expense_id) = expense_account_id() else {
            error.set(Some("Cadastre uma conta de despesa primeiro.".to_string()));
            return;
        };
        let Some(liability_id) = liability_account_id() else {
            error.set(Some("Cadastre uma conta de passivo primeiro.".to_string()));
            return;
        };
        is_saving.set(true);
        spawn(async move {
            error.set(None);
            let Some(amount_decimal) = parse_brl(&amount_value) else {
                error.set(Some("Valor inválido.".to_string()));
                is_saving.set(false);
                return;
            };
            let Ok(due_date_parsed) = NaiveDate::parse_from_str(&due_date_value, "%Y-%m-%d") else {
                error.set(Some("Data inválida.".to_string()));
                is_saving.set(false);
                return;
            };

            let result = if recurring {
                // A regra recorrente só cria ocorrências FUTURAS sozinha (ver
                // job diário em backend/app/scheduler.py) — sem gerar a
                // primeira aqui, quem cadastra uma conta mensal hoje só veria
                // a primeira cobrança amanhã, quando o cron rodar.
                match api
                    .client()
                    .create_recurring_rule(&RecurringRuleCreateRequest {
                        name: name_value.clone(),
                        amount: amount_decimal,
                        frequency: RecurrenceFrequency::Monthly,
                        start_date: due_date_parsed,
                        expense_account_id: expense_id,
                        liability_account_id: liability_id,
                        end_date: None,
                    })
                    .await
                {
                    Ok(rule) => api
                        .client()
                        .generate_recurring_occurrences(
                            rule.id,
                            &GenerateOccurrencesRequest { up_to: due_date_parsed, currency: "BRL".to_string() },
                        )
                        .await
                        .map(|_| ()),
                    Err(err) => Err(err),
                }
            } else {
                api.client()
                    .create_obligation(&ObligationCreateRequest {
                        name: name_value.clone(),
                        amount: amount_decimal,
                        due_date: due_date_parsed,
                        expense_account_id: expense_id,
                        liability_account_id: liability_id,
                        currency: "BRL".to_string(),
                    })
                    .await
                    .map(|_| ())
            };

            match result {
                Ok(()) => {
                    name.set(String::new());
                    amount.set(String::new());
                    is_recurring.set(false);
                    on_created.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_saving.set(false);
        });
    };

    rsx! {
        div { class: "card",
            h3 { "+ Conta a pagar" }
            div { class: "form-row",
                label { r#for: "new-obligation-name", class: "visually-hidden", "Nome" }
                input {
                    id: "new-obligation-name",
                    placeholder: "Nome (ex.: Aluguel)",
                    value: "{name}",
                    oninput: move |event| name.set(event.value()),
                }
                label { r#for: "new-obligation-amount", class: "visually-hidden", "Valor" }
                input {
                    id: "new-obligation-amount",
                    inputmode: "decimal",
                    placeholder: "Valor",
                    value: "{amount}",
                    oninput: move |event| amount.set(event.value()),
                }
                if let Some(parsed) = parse_brl(&amount()) {
                    span { class: "field-hint", "= R$ {format_brl(parsed)}" }
                }
                label { r#for: "new-obligation-due", class: "visually-hidden", "Vencimento" }
                input {
                    id: "new-obligation-due",
                    r#type: "date",
                    value: "{due_date}",
                    oninput: move |event| due_date.set(event.value()),
                }
                label { class: "checkbox-row",
                    input {
                        r#type: "checkbox",
                        checked: is_recurring(),
                        onchange: move |event| is_recurring.set(event.checked()),
                    }
                    span { "Repetir todo mês" }
                }
                label { r#for: "new-obligation-expense", class: "visually-hidden", "Categoria de despesa" }
                select {
                    id: "new-obligation-expense",
                    onchange: move |event| expense_account_id.set(Uuid::parse_str(&event.value()).ok()),
                    if expense_accounts.is_empty() {
                        option { value: "", "Nenhuma conta de despesa disponível" }
                    }
                    for account in expense_accounts.iter() {
                        option { value: "{account.id}", "{account.name}" }
                    }
                }
                label { r#for: "new-obligation-liability", class: "visually-hidden", "Conta de passivo" }
                select {
                    id: "new-obligation-liability",
                    onchange: move |event| liability_account_id.set(Uuid::parse_str(&event.value()).ok()),
                    if liability_accounts.is_empty() {
                        option { value: "", "Nenhuma conta de passivo disponível" }
                    }
                    for account in liability_accounts.iter() {
                        option { value: "{account.id}", "{account.name}" }
                    }
                }
                button { disabled: is_saving(), onclick: submit, "+ Conta a pagar" }
            }
            if let Some(message) = error() {
                p { class: "error", "{message}" }
            }
        }
    }
}

#[component]
fn ObligationsSection(
    obligations: Vec<ObligationResponse>,
    accounts: Vec<AccountResponse>,
    total_due_15_days: Decimal,
    on_changed: EventHandler<()>,
) -> Element {
    let today = Local::now().date_naive();
    let horizon = today + chrono::Duration::days(15);

    let pending: Vec<&ObligationResponse> = obligations
        .iter()
        .filter(|o| matches!(o.status, ObligationStatus::Pending | ObligationStatus::Overdue))
        .filter(|o| o.due_date <= horizon)
        .collect();

    let mut days = Vec::with_capacity(6);
    let mut cursor = today;
    for _ in 0..6 {
        days.push(cursor);
        cursor = cursor.succ_opt().unwrap_or(cursor);
    }

    rsx! {
        p { class: "hint", "R$ {format_brl(total_due_15_days)} a pagar nos próximos 15 dias (obrigações, parcelas e faturas)" }
        div { class: "date-strip",
            for day in days.iter() {
                DateChip { day: *day, is_today: *day == today, has_due: pending.iter().any(|o| o.due_date == *day) }
            }
        }
        if pending.is_empty() {
            p { "Nada por aqui nos próximos 15 dias." }
        } else {
            ul { class: "upcoming-list",
                for obligation in pending.iter() {
                    ObligationRow {
                        key: "{obligation.id}",
                        obligation: (*obligation).clone(),
                        accounts: accounts.clone(),
                        today,
                        on_changed,
                    }
                }
            }
        }
    }
}

#[component]
fn DateChip(day: NaiveDate, is_today: bool, has_due: bool) -> Element {
    rsx! {
        div { class: if is_today { "date-chip today" } else { "date-chip" },
            span { class: "date-chip-weekday", "{weekday_short_pt(day.weekday())}" }
            span { class: "date-chip-day", "{day.day():02}" }
            if has_due {
                span { class: "date-chip-dot" }
            }
        }
    }
}

#[component]
fn ObligationRow(
    obligation: ObligationResponse,
    accounts: Vec<AccountResponse>,
    today: NaiveDate,
    on_changed: EventHandler<()>,
) -> Element {
    let api = use_context::<ApiState>();
    let mut confirming_cancel = use_signal(|| false);
    let mut is_canceling = use_signal(|| false);
    let mut is_paying_open = use_signal(|| false);
    let mut is_paying = use_signal(|| false);
    let mut error = use_signal(|| None::<String>);
    let days_left = (obligation.due_date - today).num_days();
    let status_label = if obligation.status == ObligationStatus::Overdue {
        "Em atraso".to_string()
    } else if days_left <= 0 {
        "Vence hoje".to_string()
    } else {
        format!("Em {days_left} dia(s)")
    };

    let cash_accounts = accounts_of_kind(&accounts, AccountType::Asset);
    let mut source_account_id = use_signal({
        let cash_accounts = cash_accounts.clone();
        move || cash_accounts.first().map(|a| a.id)
    });

    let cancel = move |_| {
        let api = api.clone();
        let obligation_id = obligation.id;
        is_canceling.set(true);
        error.set(None);
        spawn(async move {
            match api.client().cancel_obligation(obligation_id).await {
                Ok(_) => {
                    on_changed.call(());
                    confirming_cancel.set(false);
                }
                Err(err) => error.set(Some(format!("Não foi possível cancelar: {err}"))),
            }
            is_canceling.set(false);
        });
    };

    let pay = {
        let obligation_id = obligation.id;
        let obligation_name = obligation.name.clone();
        let obligation_amount = obligation.amount;
        move |_| {
            let api = api.clone();
            let obligation_name = obligation_name.clone();
            let Some(source_id) = source_account_id() else {
                error.set(Some("Cadastre uma conta de ativo (dinheiro) primeiro.".to_string()));
                return;
            };
            is_paying.set(true);
            error.set(None);
            spawn(async move {
                let result = api
                    .client()
                    .create_payment(&PaymentCreateRequest {
                        description: format!("Pagamento: {obligation_name}"),
                        paid_on: Local::now().date_naive(),
                        source_account_id: source_id,
                        allocations: vec![AllocationRequest {
                            target_type: PaymentTargetType::Obligation,
                            target_id: obligation_id,
                            amount: obligation_amount,
                        }],
                        currency: "BRL".to_string(),
                    })
                    .await;
                match result {
                    Ok(_) => {
                        on_changed.call(());
                        is_paying_open.set(false);
                    }
                    Err(err) => error.set(Some(format!("Não foi possível pagar: {err}"))),
                }
                is_paying.set(false);
            });
        }
    };

    rsx! {
        li { class: if obligation.status == ObligationStatus::Overdue { "upcoming-item overdue" } else { "upcoming-item" },
            span { class: "upcoming-name", "{obligation.name}" }
            span { class: "upcoming-amount", "R$ {format_brl(obligation.amount)}" }
            span { class: "upcoming-date", "{status_label}" }
            if is_paying_open() {
                label { class: "visually-hidden", r#for: "pay-obligation-source-{obligation.id}", "Pago com" }
                select {
                    id: "pay-obligation-source-{obligation.id}",
                    onchange: move |event| source_account_id.set(Uuid::parse_str(&event.value()).ok()),
                    if cash_accounts.is_empty() {
                        option { value: "", "Nenhuma conta disponível" }
                    }
                    for account in cash_accounts.iter() {
                        option { value: "{account.id}", "{account.name}" }
                    }
                }
                button {
                    class: "link",
                    disabled: is_paying(),
                    onclick: pay,
                    if is_paying() { "Pagando..." } else { "Confirmar pagamento" },
                }
                button {
                    class: "link",
                    disabled: is_paying(),
                    onclick: move |_| is_paying_open.set(false),
                    "Voltar",
                }
            } else if confirming_cancel() {
                span { class: "hint", "Cancelar \"{obligation.name}\" (R$ {format_brl(obligation.amount)})?" }
                button {
                    class: "link error",
                    disabled: is_canceling(),
                    onclick: cancel,
                    if is_canceling() { "Cancelando..." } else { "Confirmar" },
                }
                button {
                    class: "link",
                    disabled: is_canceling(),
                    onclick: move |_| confirming_cancel.set(false),
                    "Voltar",
                }
            } else {
                button { class: "link", onclick: move |_| is_paying_open.set(true), "Marcar como paga" }
                button { class: "link error", onclick: move |_| confirming_cancel.set(true), "Cancelar" }
            }
            if let Some(message) = error() {
                p { class: "error", "{message}" }
            }
        }
    }
}

#[component]
fn NewDebtForm(accounts: Vec<AccountResponse>, on_created: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut name = use_signal(String::new);
    let mut principal_amount = use_signal(String::new);
    let mut number_of_installments = use_signal(|| "12".to_string());
    let mut first_due_date = use_signal(|| Local::now().date_naive().to_string());
    let mut contracted_on = use_signal(|| Local::now().date_naive().to_string());
    let mut is_pre_existing = use_signal(|| false);
    let mut error = use_signal(|| None::<String>);
    let mut is_saving = use_signal(|| false);

    let cash_accounts = accounts_of_kind(&accounts, AccountType::Asset);
    let liability_accounts = accounts_of_kind(&accounts, AccountType::Liability);
    let mut cash_account_id = use_signal({
        let cash_accounts = cash_accounts.clone();
        move || cash_accounts.first().map(|a| a.id)
    });
    let mut liability_account_id = use_signal({
        let liability_accounts = liability_accounts.clone();
        move || liability_accounts.first().map(|a| a.id)
    });

    // A18: liga `is_saving` antes do `spawn` — um duplo clique não pode
    // disparar duas chamadas de criação de dívida antes da primeira rodar.
    let submit = move |_| {
        if is_saving() {
            return;
        }
        let api = api.clone();
        let name_value = name();
        let principal_value = principal_amount();
        let installments_value = number_of_installments();
        let first_due_value = first_due_date();
        let contracted_on_value = contracted_on();
        let pre_existing = is_pre_existing();
        let liability_id_opt = liability_account_id();
        let Some(liability_id) = liability_id_opt else {
            error.set(Some("Cadastre uma conta de passivo primeiro.".to_string()));
            return;
        };
        // A15: dívida já existente não recebe caixa novo — não exige conta
        // de origem. Uma dívida nova continua exigindo (o dinheiro precisa
        // ter ido para algum lugar).
        let cash_id_opt = cash_account_id();
        if !pre_existing && cash_id_opt.is_none() {
            error.set(Some("Cadastre uma conta de ativo (dinheiro) primeiro.".to_string()));
            return;
        }
        is_saving.set(true);
        spawn(async move {
            error.set(None);
            let Some(principal_decimal) = parse_brl(&principal_value) else {
                error.set(Some("Valor inválido.".to_string()));
                is_saving.set(false);
                return;
            };
            let Ok(installments_int) = installments_value.parse::<i32>() else {
                error.set(Some("Número de parcelas inválido.".to_string()));
                is_saving.set(false);
                return;
            };
            let Ok(first_due_parsed) = NaiveDate::parse_from_str(&first_due_value, "%Y-%m-%d") else {
                error.set(Some("Data inválida.".to_string()));
                is_saving.set(false);
                return;
            };
            let Ok(contracted_on_parsed) = NaiveDate::parse_from_str(&contracted_on_value, "%Y-%m-%d") else {
                error.set(Some("Data de contratação inválida.".to_string()));
                is_saving.set(false);
                return;
            };
            let result = api
                .client()
                .create_debt(&DebtCreateRequest {
                    name: name_value.clone(),
                    principal_amount: principal_decimal,
                    number_of_installments: installments_int,
                    first_due_date: first_due_parsed,
                    cash_account_id: if pre_existing { None } else { cash_id_opt },
                    liability_account_id: liability_id,
                    total_interest: Decimal::ZERO,
                    interest_rate: None,
                    interest_expense_account_id: None,
                    currency: "BRL".to_string(),
                    contracted_on: Some(contracted_on_parsed),
                    is_pre_existing: pre_existing,
                })
                .await;
            match result {
                Ok(_) => {
                    name.set(String::new());
                    principal_amount.set(String::new());
                    on_created.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_saving.set(false);
        });
    };

    rsx! {
        div { class: "card",
            h3 { "+ Dívida" }
            div { class: "form-row",
                label { r#for: "new-debt-name", class: "visually-hidden", "Nome" }
                input {
                    id: "new-debt-name",
                    placeholder: "Nome (ex.: Empréstimo do carro)",
                    value: "{name}",
                    oninput: move |event| name.set(event.value()),
                }
                label { r#for: "new-debt-principal", class: "visually-hidden", "Valor principal" }
                input {
                    id: "new-debt-principal",
                    inputmode: "decimal",
                    placeholder: "Valor principal",
                    value: "{principal_amount}",
                    oninput: move |event| principal_amount.set(event.value()),
                }
                if let Some(parsed) = parse_brl(&principal_amount()) {
                    span { class: "field-hint", "= R$ {format_brl(parsed)}" }
                }
                label { r#for: "new-debt-installments", class: "visually-hidden", "Número de parcelas" }
                input {
                    id: "new-debt-installments",
                    placeholder: "Parcelas",
                    value: "{number_of_installments}",
                    oninput: move |event| number_of_installments.set(event.value()),
                }
                label { r#for: "new-debt-due", class: "visually-hidden", "Primeiro vencimento" }
                input {
                    id: "new-debt-due",
                    r#type: "date",
                    value: "{first_due_date}",
                    oninput: move |event| first_due_date.set(event.value()),
                }
                label { class: "checkbox-row",
                    input {
                        r#type: "checkbox",
                        checked: is_pre_existing(),
                        onchange: move |event| is_pre_existing.set(event.checked()),
                    }
                    span { "Dívida já existente (contraída antes de usar o app)" }
                }
                if is_pre_existing() {
                    label { r#for: "new-debt-contracted-on", class: "visually-hidden", "Quando a dívida começou" }
                    input {
                        id: "new-debt-contracted-on",
                        r#type: "date",
                        value: "{contracted_on}",
                        oninput: move |event| contracted_on.set(event.value()),
                    }
                } else {
                    label { r#for: "new-debt-cash", class: "visually-hidden", "Conta de destino do empréstimo" }
                    select {
                        id: "new-debt-cash",
                        onchange: move |event| cash_account_id.set(Uuid::parse_str(&event.value()).ok()),
                        if cash_accounts.is_empty() {
                            option { value: "", "Nenhuma conta disponível" }
                        }
                        for account in cash_accounts.iter() {
                            option { value: "{account.id}", "{account.name}" }
                        }
                    }
                }
                label { r#for: "new-debt-liability", class: "visually-hidden", "Conta de passivo" }
                select {
                    id: "new-debt-liability",
                    onchange: move |event| liability_account_id.set(Uuid::parse_str(&event.value()).ok()),
                    if liability_accounts.is_empty() {
                        option { value: "", "Nenhuma conta de passivo disponível" }
                    }
                    for account in liability_accounts.iter() {
                        option { value: "{account.id}", "{account.name}" }
                    }
                }
                button { disabled: is_saving(), onclick: submit, "+ Dívida" }
            }
            if let Some(message) = error() {
                p { class: "error", "{message}" }
            }
        }
    }
}

#[component]
fn DebtCard(debt: DebtResponse, accounts: Vec<AccountResponse>, on_changed: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let installments = use_resource(move || {
        let api = api.clone();
        let debt_id = debt.id;
        async move { api.client().list_debt_installments(debt_id).await }
    });

    rsx! {
        {match &*installments.read() {
            None => rsx! { div { class: "card", "Carregando..." } },
            Some(Err(err)) => rsx! { div { class: "card error", "Erro: {err}" } },
            Some(Ok(list)) => rsx! {
                DebtCardInner {
                    debt: debt.clone(),
                    installments: list.clone(),
                    accounts: accounts.clone(),
                    on_changed,
                }
            },
        }}
    }
}

#[component]
fn DebtCardInner(
    debt: DebtResponse,
    installments: Vec<DebtInstallmentResponse>,
    accounts: Vec<AccountResponse>,
    on_changed: EventHandler<()>,
) -> Element {
    let total = installments.len();
    let paid = installments.iter().filter(|i| i.status == InstallmentStatus::Paid).count();
    let outstanding: Decimal = installments
        .iter()
        .filter(|i| i.status == InstallmentStatus::Pending)
        .map(|i| i.principal_component + i.interest_component)
        .sum();
    let progress = if total > 0 { (paid * 100 / total) as i64 } else { 0 };

    let next_pending = installments.iter().find(|i| i.status == InstallmentStatus::Pending).cloned();

    rsx! {
        div { class: "card goal-card",
            div { class: "budget-category-label",
                span { "{debt.name}" }
                span { "R$ {format_brl(outstanding)}" }
            }
            div { class: "progress-track",
                div { class: "progress-fill ok", style: "width: {progress}%" }
            }
            p { class: "hint",
                "{paid} de {total} parcelas"
                if let Some(rate) = debt.interest_rate {
                    " · {rate}% a.m."
                }
            }
            if let Some(installment) = next_pending {
                DebtInstallmentPayRow {
                    key: "{installment.id}",
                    installment: installment.clone(),
                    accounts: accounts.clone(),
                    on_changed,
                }
            }
        }
    }
}

#[component]
fn DebtInstallmentPayRow(
    installment: DebtInstallmentResponse,
    accounts: Vec<AccountResponse>,
    on_changed: EventHandler<()>,
) -> Element {
    let api = use_context::<ApiState>();
    let mut is_paying_open = use_signal(|| false);
    let mut is_paying = use_signal(|| false);
    let mut error = use_signal(|| None::<String>);
    let total_due = installment.principal_component + installment.interest_component;

    let cash_accounts = accounts_of_kind(&accounts, AccountType::Asset);
    let mut source_account_id = use_signal({
        let cash_accounts = cash_accounts.clone();
        move || cash_accounts.first().map(|a| a.id)
    });

    let pay = {
        let installment_id = installment.id;
        move |_| {
            let api = api.clone();
            let Some(source_id) = source_account_id() else {
                error.set(Some("Cadastre uma conta de ativo (dinheiro) primeiro.".to_string()));
                return;
            };
            is_paying.set(true);
            error.set(None);
            spawn(async move {
                let result = api
                    .client()
                    .create_payment(&PaymentCreateRequest {
                        description: "Pagamento de parcela".to_string(),
                        paid_on: Local::now().date_naive(),
                        source_account_id: source_id,
                        allocations: vec![AllocationRequest {
                            target_type: PaymentTargetType::DebtInstallment,
                            target_id: installment_id,
                            amount: total_due,
                        }],
                        currency: "BRL".to_string(),
                    })
                    .await;
                match result {
                    Ok(_) => {
                        on_changed.call(());
                        is_paying_open.set(false);
                    }
                    Err(err) => error.set(Some(format!("Não foi possível pagar: {err}"))),
                }
                is_paying.set(false);
            });
        }
    };

    rsx! {
        div { class: "form-row",
            span { class: "hint",
                "Parcela {installment.installment_number} · vence {installment.due_date.format(\"%d/%m\")} · R$ {format_brl(total_due)}"
            }
            if is_paying_open() {
                select {
                    onchange: move |event| source_account_id.set(Uuid::parse_str(&event.value()).ok()),
                    if cash_accounts.is_empty() {
                        option { value: "", "Nenhuma conta disponível" }
                    }
                    for account in cash_accounts.iter() {
                        option { value: "{account.id}", "{account.name}" }
                    }
                }
                button {
                    class: "link",
                    disabled: is_paying(),
                    onclick: pay,
                    if is_paying() { "Pagando..." } else { "Confirmar" },
                }
                button {
                    class: "link",
                    disabled: is_paying(),
                    onclick: move |_| is_paying_open.set(false),
                    "Voltar",
                }
            } else {
                button { class: "link", onclick: move |_| is_paying_open.set(true), "Marcar como paga" }
            }
            if let Some(message) = error() {
                p { class: "error", "{message}" }
            }
        }
    }
}
