use app_core::types::{CashflowWeek, DashboardResponse, MonthSummaryResponse};
use chrono::{Datelike, Local, Timelike};
use dioxus::prelude::*;
use rust_decimal::prelude::ToPrimitive;
use rust_decimal::Decimal;

use crate::api_state::ApiState;
use crate::date_fmt::{month_full_pt, weekday_full_pt};
use crate::money::format_brl;
use crate::view::View;

fn greeting(hour: u32) -> &'static str {
    if hour < 12 {
        "Bom dia!"
    } else if hour < 18 {
        "Boa tarde!"
    } else {
        "Boa noite!"
    }
}

#[component]
pub fn DashboardPage(on_navigate: EventHandler<View>) -> Element {
    let api = use_context::<ApiState>();

    let dashboard = use_resource(move || {
        let api = api.clone();
        async move { api.client().dashboard().await }
    });
    let budget = use_resource(move || {
        let api = api.clone();
        async move { api.client().planning_summary(Local::now().date_naive().with_day(1).unwrap()).await }
    });
    // U10: "Ainda não há contas..." só devia aparecer quando é verdade — antes
    // dependia só de `data.upcoming` estar vazio, que também acontece com
    // contas/cartões já cadastrados, só sem nada vencendo nos próximos 30 dias.
    let accounts = use_resource(move || {
        let api = api.clone();
        async move { api.client().list_accounts().await }
    });

    let now = Local::now();
    let today_label = format!(
        "{}, {} de {}",
        weekday_full_pt(now.weekday()),
        now.day(),
        month_full_pt(now.month())
    );

    rsx! {
        div { class: "dash-header",
            div {
                p { class: "dash-date", "{today_label}" }
                h2 { class: "dash-title", "{greeting(now.hour())} Aqui está o resumo do seu mês." }
            }
            button { class: "btn-accent", onclick: move |_| on_navigate.call(View::Transactions), "+ Nova transação" }
        }

        {match &*dashboard.read() {
            None => rsx! { p { "Carregando..." } },
            Some(Err(err)) => rsx! { p { class: "error", "Erro ao carregar: {err}" } },
            Some(Ok(data)) => rsx! {
                DashboardContent {
                    data: data.clone(),
                    budget: budget.read().clone(),
                    has_accounts: matches!(&*accounts.read(), Some(Ok(list)) if !list.is_empty()),
                    on_navigate,
                }
            },
        }}
    }
}

#[component]
fn DashboardContent(
    data: DashboardResponse,
    budget: Option<Result<MonthSummaryResponse, app_core::ApiError>>,
    has_accounts: bool,
    on_navigate: EventHandler<View>,
) -> Element {
    let next_invoice_due = data
        .open_invoices
        .next_due_date
        .map(|d| d.format("%d/%m").to_string())
        .unwrap_or_else(|| "—".to_string());

    rsx! {
        div { class: "summary-cards",
            div { class: "card",
                p { class: "card-label", "Patrimônio líquido" }
                p { class: "amount", "R$ {format_brl(data.net_worth.net_worth)}" }
            }
            div { class: "card",
                p { class: "card-label", "Receitas do mês" }
                p { class: "amount positive", "R$ {format_brl(data.month_income)}" }
            }
            div { class: "card",
                p { class: "card-label", "Despesas do mês" }
                p { class: "amount negative", "R$ {format_brl(data.month_expense)}" }
            }
            div { class: "card",
                p { class: "card-label", "Faturas abertas" }
                p { class: "amount", "R$ {format_brl(data.open_invoices.total)}" }
                p { class: "hint", "{data.open_invoices.card_count} cartão(ões) · vence {next_invoice_due}" }
            }
        }

        div { class: "dash-grid",
            div { class: "card chart-card",
                div { class: "card-header-row",
                    h3 { "Saídas previstas por semana" }
                    span { class: "hint", "Obrigações, parcelas e faturas conhecidas" }
                }
                CashflowChart { weeks: data.cashflow_weeks.clone() }
                p { class: "hint", "Soma apenas compromissos já cadastrados; não projeta receitas futuras." }
            }

            div { class: "card budget-card",
                div { class: "card-header-row",
                    h3 { "Orçamento do mês" }
                    button { class: "link-button", onclick: move |_| on_navigate.call(View::Planning), "Gerenciar" }
                }
                {match budget {
                    None => rsx! { p { "Carregando..." } },
                    Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                    Some(Ok(summary)) => rsx! { BudgetSummaryWidget { summary } },
                }}
            }
        }

        div { class: "card",
            h3 { "Próximos vencimentos" }
            if data.upcoming.is_empty() {
                p { "Nada por aqui." }
                if has_accounts {
                    p { class: "hint", "Nenhum vencimento nos próximos 30 dias." }
                } else {
                    p { class: "hint", "Ainda não há contas, cartões ou obrigações cadastradas aqui." }
                    button {
                        class: "link-button",
                        onclick: move |_| on_navigate.call(View::Accounts),
                        "Cadastrar minha primeira conta",
                    }
                }
            } else {
                ul { class: "upcoming-list",
                    for item in data.upcoming.iter() {
                        li {
                            key: "{item.id}",
                            class: if item.is_overdue { "upcoming-item overdue" } else { "upcoming-item" },
                            span { class: "upcoming-name", "{item.name}" }
                            span { class: "upcoming-amount", "R$ {format_brl(item.amount)}" }
                            span { class: "upcoming-date", "{item.due_date.format(\"%d/%m\")}" }
                        }
                    }
                }
            }
        }
    }
}

#[component]
fn CashflowChart(weeks: Vec<CashflowWeek>) -> Element {
    let max_amount = weeks
        .iter()
        .map(|w| w.amount)
        .fold(Decimal::ZERO, |acc, v| if v > acc { v } else { acc });

    rsx! {
        div { class: "cashflow-chart",
            for week in weeks.iter() {
                div { class: "cashflow-bar-wrap",
                    span { class: "cashflow-amount", "R$ {format_brl(week.amount)}" }
                    div {
                        class: "cashflow-bar",
                        style: "height: {bar_height(week.amount, max_amount)}%; min-height: {bar_min_height_px(week.amount)}px",
                    }
                    span { class: "cashflow-label", "{week.week_label}" }
                }
            }
        }
        // U12: alternativa textual equivalente ao gráfico, para leitor de tela.
        table { class: "visually-hidden",
            caption { "Saídas previstas por semana, em formato de tabela" }
            thead { tr { th { "Semana" } th { "Valor" } } }
            tbody {
                for week in weeks.iter() {
                    tr { td { "{week.week_label}" } td { "R$ {format_brl(week.amount)}" } }
                }
            }
        }
    }
}

fn bar_height(amount: Decimal, max_amount: Decimal) -> i64 {
    // U12: semana sem nada previsto (amount <= 0) não mostra barra, em vez
    // de uma altura mínima fixa como se houvesse valor.
    if amount <= Decimal::ZERO || max_amount <= Decimal::ZERO {
        return 0;
    }
    let ratio = (amount / max_amount) * Decimal::from(100);
    ratio.round().to_i64().unwrap_or(2).max(2)
}

fn bar_min_height_px(amount: Decimal) -> i64 {
    if amount <= Decimal::ZERO {
        0
    } else {
        4
    }
}

#[component]
fn BudgetSummaryWidget(summary: MonthSummaryResponse) -> Element {
    rsx! {
        div { class: "budget-summary",
            div {
                class: "budget-gauge",
                style: "--pct: {summary.percent_used.min(rust_decimal::Decimal::from(100))}",
                span { "{summary.percent_used}%" }
            }
            div { class: "budget-totals",
                p { "Orçado: " strong { "R$ {format_brl(summary.budgeted_total)}" } }
                p { "Gasto: " strong { "R$ {format_brl(summary.spent_total)}" } }
                p { "Disponível: " strong { "R$ {format_brl(summary.available)}" } }
            }
        }
        if summary.categories.is_empty() {
            p { class: "hint", "Nenhum orçamento definido para este mês." }
        } else {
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
                                    app_core::types::BudgetStatus::Ok => "progress-fill ok",
                                    app_core::types::BudgetStatus::Warning => "progress-fill warning",
                                    app_core::types::BudgetStatus::Over => "progress-fill over",
                                },
                                style: "width: {progress_width(category.spent, category.budgeted_amount)}%",
                            }
                        }
                        if category.status == app_core::types::BudgetStatus::Over {
                            p { class: "budget-warning",
                                "{category.category_name} passou do orçamento em R$ {format_brl(category.spent - category.budgeted_amount)}"
                            }
                        } else if category.status == app_core::types::BudgetStatus::Warning {
                            p { class: "budget-warning",
                                "Perto do limite: faltam R$ {format_brl(category.budgeted_amount - category.spent)}"
                            }
                        }
                    }
                }
            }
        }
    }
}

fn progress_width(spent: Decimal, budgeted: Decimal) -> i64 {
    if budgeted <= Decimal::ZERO {
        return 100;
    }
    ((spent / budgeted) * Decimal::from(100))
        .round()
        .to_i64()
        .unwrap_or(0)
        .clamp(0, 100)
}
