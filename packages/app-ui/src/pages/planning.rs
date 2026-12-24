use app_core::types::{
    BudgetSetRequest, BudgetStatus, CategoryResponse, ContributionCreateRequest, GoalCreateRequest,
    GoalResponse, MonthSummaryResponse,
};
use chrono::{Datelike, Local};
use dioxus::prelude::*;
use rust_decimal::Decimal;
use uuid::Uuid;

use crate::api_state::ApiState;
use crate::money::{format_brl, parse_brl};

#[component]
pub fn PlanningPage() -> Element {
    let api = use_context::<ApiState>();
    let mut refresh = use_signal(|| 0u32);
    let current_month = Local::now().date_naive().with_day(1).unwrap();

    let categories = use_resource(move || {
        let api = api.clone();
        async move { api.client().list_categories().await }
    });

    let summary = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().planning_summary(current_month).await }
    });

    let goals = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().list_goals().await }
    });

    rsx! {
        div { class: "page",
            h2 { "Planejamento" }

            h3 { "Orçamento do mês" }
            {match &*categories.read() {
                None => rsx! { p { "Carregando categorias..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(category_list)) => rsx! {
                    BudgetForm {
                        categories: category_list.clone(),
                        month: current_month,
                        on_saved: move |_| refresh.set(refresh() + 1),
                    }
                },
            }}
            {match &*summary.read() {
                None => rsx! { p { "Carregando orçamento..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(data)) => rsx! {
                    BudgetSummary { summary: data.clone(), on_changed: move |_| refresh.set(refresh() + 1) }
                },
            }}

            h3 { "Metas" }
            GoalForm { on_created: move |_| refresh.set(refresh() + 1) }
            {match &*goals.read() {
                None => rsx! { p { "Carregando metas..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(list)) => rsx! {
                    GoalsList { goals: list.clone(), on_contributed: move |_| refresh.set(refresh() + 1) }
                },
            }}
        }
    }
}

#[component]
fn BudgetForm(categories: Vec<CategoryResponse>, month: chrono::NaiveDate, on_saved: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut category_id = use_signal({
        let categories = categories.clone();
        move || categories.first().map(|c| c.id)
    });
    let mut amount = use_signal(String::new);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    let submit = move |_| {
        if is_loading() {
            return;
        }
        let api = api.clone();
        let amount_value = amount();
        let Some(category) = category_id() else {
            error.set(Some("Cadastre uma categoria de despesa primeiro.".to_string()));
            return;
        };
        spawn(async move {
            error.set(None);
            let Some(amount_decimal) = parse_brl(&amount_value) else {
                error.set(Some("Valor inválido.".to_string()));
                return;
            };
            is_loading.set(true);
            let result = api
                .client()
                .set_budget(&BudgetSetRequest { category_id: category, month, budgeted_amount: amount_decimal })
                .await;
            match result {
                Ok(_) => {
                    amount.set(String::new());
                    on_saved.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    rsx! {
        div { class: "form-row",
            select {
                onchange: move |event| category_id.set(Uuid::parse_str(&event.value()).ok()),
                for category in categories.iter() {
                    option { value: "{category.id}", "{category.name}" }
                }
            }
            label { class: "visually-hidden", r#for: "planning-budget-amount", "Valor orçado" }
            input {
                id: "planning-budget-amount",
                inputmode: "decimal",
                placeholder: "Valor orçado",
                value: "{amount}",
                oninput: move |event| amount.set(event.value()),
            }
            if let Some(parsed) = parse_brl(&amount()) {
                span { class: "field-hint", "= R$ {format_brl(parsed)}" }
            }
            button {
                disabled: is_loading(),
                onclick: submit,
                if is_loading() { "Salvando..." } else { "Definir orçamento" },
            }
        }
        if let Some(message) = error() {
            p { class: "error", "{message}" }
        }
    }
}

#[component]
fn BudgetSummary(summary: MonthSummaryResponse, on_changed: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut error = use_signal(|| None::<String>);

    if summary.categories.is_empty() {
        return rsx! { p { "Nenhum orçamento definido para este mês." } };
    }

    rsx! {
        div { class: "budget-summary",
            div {
                class: "budget-gauge",
                style: "--pct: {summary.percent_used.min(Decimal::from(100))}",
                span { "{summary.percent_used}%" }
            }
            div { class: "budget-totals",
                p { "Orçado: " strong { "R$ {format_brl(summary.budgeted_total)}" } }
                p { "Gasto: " strong { "R$ {format_brl(summary.spent_total)}" } }
                p { "Disponível: " strong { "R$ {format_brl(summary.available)}" } }
            }
        }
        // BL-06: compra de cartão, obrigação ou transação sem categoria
        // escolhida não aparece em nenhum orçamento — sem esta linha, a
        // soma dos cartões acima nunca batia com "Despesas do mês" do
        // painel sempre que houvesse gasto não categorizado.
        if summary.uncategorized_spent > Decimal::ZERO {
            p { class: "hint", "Sem categoria: R$ {format_brl(summary.uncategorized_spent)}" }
        }
        div { class: "budget-categories",
            for category in summary.categories.iter() {
                div { class: "budget-category-row",
                    div { class: "budget-category-label",
                        span { "{category.category_name}" }
                        span { "R$ {format_brl(category.spent)} / {format_brl(category.budgeted_amount)}" }
                    }
                    div { class: "progress-track",
                        div {
                            class: match category.status {
                                BudgetStatus::Ok => "progress-fill ok",
                                BudgetStatus::Warning => "progress-fill warning",
                                BudgetStatus::Over => "progress-fill over",
                            },
                            style: "width: {progress_width(category.spent, category.budgeted_amount)}%",
                        }
                    }
                    if category.status == BudgetStatus::Over {
                        p { class: "budget-warning",
                            "{category.category_name} passou do orçamento em R$ {format_brl(category.spent - category.budgeted_amount)}"
                        }
                    } else if category.status == BudgetStatus::Warning {
                        p { class: "budget-warning",
                            "Perto do limite: faltam R$ {format_brl(category.budgeted_amount - category.spent)}"
                        }
                    }
                    // U14: antes não havia jeito de excluir um orçamento de
                    // categoria já definido, só de sobrescrever o valor.
                    button {
                        r#type: "button",
                        class: "link error",
                        onclick: {
                            let api = api.clone();
                            let budget_id = category.budget_id;
                            move |_| {
                                let api = api.clone();
                                spawn(async move {
                                    error.set(None);
                                    match api.client().delete_budget(budget_id).await {
                                        Ok(()) => on_changed.call(()),
                                        Err(err) => error.set(Some(err.to_string())),
                                    }
                                });
                            }
                        },
                        "Excluir orçamento",
                    }
                }
            }
        }
        if let Some(message) = error() {
            p { class: "error", role: "alert", "{message}" }
        }
    }
}

fn progress_width(spent: Decimal, budgeted: Decimal) -> i64 {
    use rust_decimal::prelude::ToPrimitive;
    if budgeted <= Decimal::ZERO {
        return 100;
    }
    ((spent / budgeted) * Decimal::from(100))
        .round()
        .to_i64()
        .unwrap_or(0)
        .clamp(0, 100)
}

#[component]
fn GoalForm(on_created: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut name = use_signal(String::new);
    let mut target_amount = use_signal(String::new);
    let mut target_date = use_signal(String::new);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    let submit = move |event: FormEvent| {
        event.prevent_default();
        if is_loading() {
            return;
        }
        let api = api.clone();
        let name_value = name();
        let target_value = target_amount();
        let target_date_value = target_date();
        spawn(async move {
            error.set(None);
            let Some(target_decimal) = parse_brl(&target_value) else {
                error.set(Some("Valor inválido.".to_string()));
                return;
            };
            // U14: antes a meta era sempre criada sem prazo (`target_date:
            // None` fixo) — sem prazo, o alerta de "meta fora do previsto"
            // nunca tinha o que comparar e nunca disparava.
            let target_date_parsed = if target_date_value.trim().is_empty() {
                None
            } else {
                match chrono::NaiveDate::parse_from_str(&target_date_value, "%Y-%m-%d") {
                    Ok(parsed) => Some(parsed),
                    Err(_) => {
                        error.set(Some("Prazo inválido.".to_string()));
                        return;
                    }
                }
            };
            is_loading.set(true);
            let result = api
                .client()
                .create_goal(&GoalCreateRequest {
                    name: name_value,
                    target_amount: target_decimal,
                    target_date: target_date_parsed,
                })
                .await;
            match result {
                Ok(_) => {
                    name.set(String::new());
                    target_amount.set(String::new());
                    target_date.set(String::new());
                    on_created.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    rsx! {
        form { onsubmit: submit, class: "form-row",
            label { class: "visually-hidden", r#for: "planning-goal-name", "Nome da meta" }
            input {
                id: "planning-goal-name",
                placeholder: "Nome da meta",
                value: "{name}",
                oninput: move |event| name.set(event.value()),
            }
            label { class: "visually-hidden", r#for: "planning-goal-target", "Valor alvo" }
            input {
                id: "planning-goal-target",
                inputmode: "decimal",
                placeholder: "Valor alvo",
                value: "{target_amount}",
                oninput: move |event| target_amount.set(event.value()),
            }
            if let Some(parsed) = parse_brl(&target_amount()) {
                span { class: "field-hint", "= R$ {format_brl(parsed)}" }
            }
            label { class: "visually-hidden", r#for: "planning-goal-target-date", "Prazo (opcional)" }
            input {
                id: "planning-goal-target-date",
                r#type: "date",
                title: "Prazo (opcional)",
                value: "{target_date}",
                oninput: move |event| target_date.set(event.value()),
            }
            button {
                r#type: "submit",
                disabled: is_loading(),
                if is_loading() { "Criando..." } else { "+ Nova meta" },
            }
        }
        if let Some(message) = error() {
            p { class: "error", role: "alert", "{message}" }
        }
    }
}

#[component]
fn GoalsList(goals: Vec<GoalResponse>, on_contributed: EventHandler<()>) -> Element {
    if goals.is_empty() {
        return rsx! { p { "Nenhuma meta cadastrada." } };
    }

    rsx! {
        div { class: "goals-grid",
            for goal in goals.iter() {
                GoalCard { key: "{goal.id}", goal: goal.clone(), on_contributed }
            }
        }
    }
}

#[component]
fn GoalCard(goal: GoalResponse, on_contributed: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut contribution_amount = use_signal(String::new);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    let goal_id = goal.id;
    let mut confirming_delete = use_signal(|| false);

    let add_contribution = move |event: FormEvent| {
        event.prevent_default();
        if is_loading() {
            return;
        }
        let api = api.clone();
        let amount_value = contribution_amount();
        spawn(async move {
            error.set(None);
            let Some(amount_decimal) = parse_brl(&amount_value) else {
                error.set(Some("Valor inválido.".to_string()));
                return;
            };
            is_loading.set(true);
            let result = api
                .client()
                .add_contribution(
                    goal_id,
                    &ContributionCreateRequest {
                        amount: amount_decimal,
                        contributed_on: Local::now().date_naive(),
                    },
                )
                .await;
            match result {
                Ok(_) => {
                    contribution_amount.set(String::new());
                    on_contributed.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    // U14: "aporte desfeito" — remove o aporte mais recente e devolve o
    // valor a `current_amount` (ver PlanningService.undo_last_contribution).
    let undo_contribution = move |_| {
        if is_loading() {
            return;
        }
        let api = api.clone();
        spawn(async move {
            is_loading.set(true);
            error.set(None);
            match api.client().undo_last_contribution(goal_id).await {
                Ok(_) => on_contributed.call(()),
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    let delete_goal = move |_| {
        if is_loading() {
            return;
        }
        let api = api.clone();
        spawn(async move {
            is_loading.set(true);
            error.set(None);
            match api.client().delete_goal(goal_id).await {
                Ok(()) => on_contributed.call(()),
                Err(err) => {
                    confirming_delete.set(false);
                    error.set(Some(err.to_string()));
                }
            }
            is_loading.set(false);
        });
    };

    rsx! {
        div { class: "card goal-card",
            div { class: "budget-category-label",
                span { "{goal.name}" }
                span { "R$ {format_brl(goal.current_amount)} / {format_brl(goal.target_amount)}" }
            }
            div { class: "progress-track",
                div { class: "progress-fill ok", style: "width: {progress_width(goal.current_amount, goal.target_amount)}%" }
            }
            if let Some(target_date) = goal.target_date {
                p { class: "hint", "Prazo: {target_date.format(\"%d/%m/%Y\")}" }
            }
            if let Some(projected) = goal.projected_completion {
                p { class: "hint", "Previsão: {projected.format(\"%m/%Y\")}" }
            }
            form { onsubmit: add_contribution, class: "form-row",
                label { class: "visually-hidden", r#for: "planning-contribution-{goal_id}", "Valor do aporte" }
                input {
                    id: "planning-contribution-{goal_id}",
                    inputmode: "decimal",
                    placeholder: "Aporte",
                    value: "{contribution_amount}",
                    oninput: move |event| contribution_amount.set(event.value()),
                }
                if let Some(parsed) = parse_brl(&contribution_amount()) {
                    span { class: "field-hint", "= R$ {format_brl(parsed)}" }
                }
                button {
                    r#type: "submit",
                    disabled: is_loading(),
                    if is_loading() { "Aportando..." } else { "+ Aportar" },
                }
            }
            div { class: "form-row",
                button {
                    r#type: "button",
                    class: "link",
                    disabled: is_loading() || goal.current_amount <= Decimal::ZERO,
                    onclick: undo_contribution,
                    "Desfazer último aporte",
                }
                if confirming_delete() {
                    span { class: "hint", "Excluir esta meta? " }
                    button { r#type: "button", class: "link error", disabled: is_loading(), onclick: delete_goal, "Confirmar" }
                    button {
                        r#type: "button",
                        class: "link",
                        disabled: is_loading(),
                        onclick: move |_| confirming_delete.set(false),
                        "Voltar",
                    }
                } else {
                    button {
                        r#type: "button",
                        class: "link error",
                        disabled: is_loading(),
                        onclick: move |_| confirming_delete.set(true),
                        "Excluir meta",
                    }
                }
            }
            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}
