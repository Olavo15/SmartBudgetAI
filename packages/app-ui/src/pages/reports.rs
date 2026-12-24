use app_core::types::{
    CategoryHabitResponse, CategorySpend, EconomicIndicatorResponse, EvaluationSummaryResponse,
    FeedbackCreateRequest, FeedbackRating, ForecastAccuracyResponse, Highlight, MonthForecastResponse,
    MonthlyTotals, RecurringPatternResponse, ReportsOverviewResponse, TrendDirection,
};
use chrono::Datelike;
use dioxus::prelude::*;
use rust_decimal::prelude::ToPrimitive;
use rust_decimal::Decimal;

use crate::api_state::ApiState;
use crate::date_fmt::month_short_pt;
use crate::money::format_brl;

#[component]
pub fn ReportsPage() -> Element {
    let api = use_context::<ApiState>();
    let mut months = use_signal(|| 6u32);

    let overview = use_resource(move || {
        let api = api.clone();
        let period = months();
        async move { api.client().reports_overview(period).await }
    });

    let forecast = use_resource(move || {
        let api = api.clone();
        async move { api.client().forecast_next_month().await }
    });

    let habits = use_resource(move || {
        let api = api.clone();
        async move { api.client().category_habits(6).await }
    });

    let recurring = use_resource(move || {
        let api = api.clone();
        async move { api.client().recurring_patterns(6).await }
    });

    let indicators = use_resource(move || {
        let api = api.clone();
        async move { api.client().latest_indicators().await }
    });

    let evaluation = use_resource(move || {
        let api = api.clone();
        async move { api.client().evaluation_summary().await }
    });

    rsx! {
        div { class: "page",
            h2 { "Relatórios" }
            div { class: "form-row",
                button {
                    class: if months() == 3 { "sidebar-link active" } else { "sidebar-link" },
                    onclick: move |_| months.set(3),
                    "3 meses",
                }
                button {
                    class: if months() == 6 { "sidebar-link active" } else { "sidebar-link" },
                    onclick: move |_| months.set(6),
                    "6 meses",
                }
                button {
                    class: if months() == 12 { "sidebar-link active" } else { "sidebar-link" },
                    onclick: move |_| months.set(12),
                    "12 meses",
                }
            }
            {match &*overview.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(data)) => rsx! { ReportsOverviewView { data: data.clone() } },
            }}

            h3 { "Previsão para o próximo mês" }
            {match &*forecast.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(data)) => rsx! { ForecastCard { forecast: data.clone() } },
            }}

            h3 { "Hábitos de consumo" }
            div { class: "dash-grid",
                div { class: "card",
                    h3 { "Tendência por categoria" }
                    {match &*habits.read() {
                        None => rsx! { p { "Carregando..." } },
                        Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                        Some(Ok(list)) if list.is_empty() => rsx! { p { "Sem dados suficientes ainda." } },
                        Some(Ok(list)) => rsx! {
                            div { class: "budget-categories",
                                for habit in list.iter() {
                                    HabitRow { habit: habit.clone() }
                                }
                            }
                        },
                    }}
                }
                div { class: "card",
                    h3 { "Recorrências detectadas" }
                    {match &*recurring.read() {
                        None => rsx! { p { "Carregando..." } },
                        Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                        Some(Ok(list)) if list.is_empty() => rsx! {
                            p { "Nenhuma recorrência detectada ainda (precisa de ao menos 3 meses com a mesma descrição)." }
                        },
                        Some(Ok(list)) => rsx! {
                            div { class: "goals-list",
                                for pattern in list.iter() {
                                    RecurringPatternCard { pattern: pattern.clone() }
                                }
                            }
                        },
                    }}
                }
            }

            h3 { "Indicadores econômicos" }
            {match &*indicators.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(list)) if list.is_empty() => rsx! { p { "Sem indicadores disponíveis ainda." } },
                Some(Ok(list)) => rsx! {
                    div { class: "summary-cards",
                        for indicator in list.iter() {
                            IndicatorCard { indicator: indicator.clone() }
                        }
                    }
                },
            }}

            h3 { "Qualidade" }
            p { class: "hint",
                "Medido contra o que realmente aconteceu depois — nenhum número aqui é uma garantia, é uma estatística sobre o histórico real."
            }
            {match &*evaluation.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(data)) => rsx! { EvaluationView { data: data.clone() } },
            }}
        }
    }
}

#[component]
fn EvaluationView(data: EvaluationSummaryResponse) -> Element {
    rsx! {
        div { class: "dash-grid",
            div { class: "card",
                h3 { "Previsões vs. realidade" }
                if data.forecast_accuracy.is_empty() {
                    p { "Ainda não há mês previsto que já tenha fechado para comparar." }
                } else {
                    div { class: "budget-categories",
                        for item in data.forecast_accuracy.iter() {
                            ForecastAccuracyRow { item: item.clone() }
                        }
                    }
                }
            }
            div { class: "card",
                h3 { "Sugestão de categoria" }
                if data.categorization_accuracy.evaluated_count == 0 {
                    p { "Ainda sem avaliações suficientes (precisa de sugestões já feitas)." }
                } else {
                    p { class: "amount",
                        "{data.categorization_accuracy.accuracy_pct.map(|v| v.to_string()).unwrap_or_default()}%"
                    }
                    p { class: "hint",
                        "{data.categorization_accuracy.matched_count} de {data.categorization_accuracy.evaluated_count} sugestões bateram com a escolha real"
                    }
                }
                h3 { "Feedback por tipo de insight" }
                if data.feedback_quality.is_empty() {
                    p { "Ainda sem feedback registrado." }
                } else {
                    div { class: "budget-categories",
                        for item in data.feedback_quality.iter() {
                            div { class: "budget-category-row",
                                div { class: "budget-category-label",
                                    span { "{item.subject_type}" }
                                    span {
                                        "{item.helpful_count} útil / {item.not_helpful_count} não útil"
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

#[component]
fn ForecastAccuracyRow(item: ForecastAccuracyResponse) -> Element {
    rsx! {
        div { class: "budget-category-row",
            div { class: "budget-category-label",
                span { "{month_short_pt(item.horizon_month.month())}" }
                span {
                    "Receita: R$ {item.predicted_income.map(format_brl).unwrap_or_else(|| \"—\".to_string())} previsto / R$ {format_brl(item.actual_income)} real"
                }
            }
            p { class: "hint",
                "Despesa: R$ {item.predicted_expense.map(format_brl).unwrap_or_else(|| \"—\".to_string())} previsto / R$ {format_brl(item.actual_expense)} real"
                if let Some(error) = item.income_error_pct {
                    " · erro na receita: {error}%"
                }
                if let Some(error) = item.expense_error_pct {
                    " · erro na despesa: {error}%"
                }
            }
        }
    }
}

#[component]
fn IndicatorCard(indicator: EconomicIndicatorResponse) -> Element {
    rsx! {
        div { class: "card",
            p { class: "card-label", "{indicator.series_name}" }
            p { class: "amount", "{indicator.value} {indicator.unit}" }
            p { class: "hint", "Banco Central do Brasil · {indicator.reference_date.format(\"%d/%m/%Y\")}" }
        }
    }
}

#[component]
fn ReportsOverviewView(data: ReportsOverviewResponse) -> Element {
    rsx! {
        div { class: "card",
            h3 { "Receitas e despesas por mês" }
            MonthlyBars { months: data.months.clone() }
        }
        div { class: "dash-grid",
            div { class: "card",
                h3 { "Gasto por categoria (mês atual)" }
                if data.category_breakdown.is_empty() {
                    p { "Sem despesas categorizadas neste mês." }
                } else {
                    {
                        let max = data
                            .category_breakdown
                            .iter()
                            .map(|c| c.amount)
                            .fold(Decimal::ZERO, |acc, v| if v > acc { v } else { acc });
                        rsx! {
                            div { class: "budget-categories",
                                for category in data.category_breakdown.iter() {
                                    CategoryBar { category: category.clone(), max }
                                }
                            }
                        }
                    }
                }
            }
            div { class: "card",
                h3 { "Destaques do período" }
                if data.highlights.is_empty() {
                    p { "Sem destaques com os dados atuais." }
                } else {
                    div { class: "goals-list",
                        for highlight in data.highlights.iter() {
                            HighlightCard { highlight: highlight.clone() }
                        }
                    }
                }
            }
        }
    }
}

#[component]
fn MonthlyBars(months: Vec<MonthlyTotals>) -> Element {
    let max_amount = months
        .iter()
        .flat_map(|m| [m.income, m.expense])
        .fold(Decimal::ZERO, |acc, v| if v > acc { v } else { acc });

    rsx! {
        // U12: legenda explícita (as barras eram só verde/laranja, sem
        // texto nenhum dizendo qual é qual — WCAG 1.4.1).
        div { class: "chart-legend",
            span { class: "chart-legend-item", span { class: "chart-legend-swatch income" } "Receita" }
            span { class: "chart-legend-item", span { class: "chart-legend-swatch expense" } "Despesa" }
        }
        div { class: "cashflow-chart",
            for month in months.iter() {
                div { class: "cashflow-bar-wrap",
                    div { class: "monthly-bar-pair",
                        div {
                            class: "cashflow-bar income",
                            style: "height: {bar_height(month.income, max_amount)}%; min-height: {bar_min_height_px(month.income)}px",
                            title: "Receita: R$ {format_brl(month.income)}",
                        }
                        div {
                            class: "cashflow-bar expense",
                            style: "height: {bar_height(month.expense, max_amount)}%; min-height: {bar_min_height_px(month.expense)}px",
                            title: "Despesa: R$ {format_brl(month.expense)}",
                        }
                    }
                    // U12: valor visível (não só a altura da barra) — sem
                    // isso, o valor exato só dava para ver passando o mouse
                    // (title), inacessível a toque/teclado.
                    span { class: "cashflow-amount", "R$ {format_brl(month.income)}" }
                    span { class: "cashflow-amount negative", "R$ {format_brl(month.expense)}" }
                    span { class: "cashflow-label", "{month_short_pt(month.month.month())}" }
                }
            }
        }
        // U12: alternativa textual equivalente ao gráfico, para leitor de
        // tela (WCAG 1.1.1) — as barras sozinhas não têm nenhum texto
        // associado que um leitor de tela consiga anunciar.
        table { class: "visually-hidden",
            caption { "Receitas e despesas por mês, em formato de tabela" }
            thead {
                tr { th { "Mês" } th { "Receita" } th { "Despesa" } }
            }
            tbody {
                for month in months.iter() {
                    tr {
                        td { "{month_short_pt(month.month.month())}/{month.month.year()}" }
                        td { "R$ {format_brl(month.income)}" }
                        td { "R$ {format_brl(month.expense)}" }
                    }
                }
            }
        }
    }
}

fn bar_height(amount: Decimal, max_amount: Decimal) -> i64 {
    // U12: mês sem movimento (amount <= 0) não mostra barra nenhuma — antes,
    // o `.max(4)`/`return 4` davam uma altura mínima mesmo para valor zero,
    // como se houvesse gasto/receita onde não há nenhum.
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
fn CategoryBar(category: CategorySpend, max: Decimal) -> Element {
    let width = if max > Decimal::ZERO {
        ((category.amount / max) * Decimal::from(100)).round().to_i64().unwrap_or(0).clamp(0, 100)
    } else {
        0
    };
    rsx! {
        div { class: "budget-category-row",
            div { class: "budget-category-label",
                span { "{category.category}" }
                span { "R$ {format_brl(category.amount)}" }
            }
            div { class: "progress-track",
                div { class: "progress-fill ok", style: "width: {width}%" }
            }
        }
    }
}

#[component]
fn HighlightCard(highlight: Highlight) -> Element {
    let tone_class = match highlight.tone.as_str() {
        "positive" => "highlight-card positive",
        "negative" => "highlight-card negative",
        "warning" => "highlight-card warning",
        _ => "highlight-card neutral",
    };
    rsx! {
        div { class: "{tone_class}",
            strong { "{highlight.title}" }
            p { "{highlight.detail}" }
            FeedbackButtons { subject_type: "highlight".to_string(), subject_key: highlight.title.clone() }
        }
    }
}

#[component]
fn ForecastCard(forecast: MonthForecastResponse) -> Element {
    if forecast.insufficient_history {
        return rsx! {
            div { class: "card",
                p { "Ainda não há histórico suficiente para projetar o próximo mês." }
            }
        };
    }

    rsx! {
        div { class: "card",
            p { class: "hint",
                "Baseline estatístico sobre os últimos {forecast.basis_months} meses — não é uma garantia, é uma estimativa com incerteza."
            }
            div { class: "summary-cards",
                if let Some(income) = &forecast.income {
                    div { class: "card",
                        p { class: "card-label", "Receita prevista" }
                        p { class: "amount positive", "R$ {format_brl(income.expected)}" }
                        p { class: "hint", "Entre R$ {format_brl(income.lower)} e R$ {format_brl(income.upper)}" }
                    }
                }
                if let Some(expense) = &forecast.expense {
                    div { class: "card",
                        p { class: "card-label", "Despesa prevista" }
                        p { class: "amount negative", "R$ {format_brl(expense.expected)}" }
                        p { class: "hint", "Entre R$ {format_brl(expense.lower)} e R$ {format_brl(expense.upper)}" }
                    }
                }
                if let Some(net_worth) = &forecast.projected_net_worth {
                    div { class: "card",
                        p { class: "card-label", "Patrimônio projetado" }
                        p { class: "amount", "R$ {format_brl(net_worth.expected)}" }
                        p { class: "hint", "Entre R$ {format_brl(net_worth.lower)} e R$ {format_brl(net_worth.upper)}" }
                    }
                }
            }
            FeedbackButtons {
                subject_type: "forecast".to_string(),
                subject_key: format!("forecast:{}", forecast.horizon_month),
            }
        }
    }
}

#[component]
fn HabitRow(habit: CategoryHabitResponse) -> Element {
    let (trend_label, trend_class) = match habit.trend {
        TrendDirection::Up => ("↑ subindo", "overdue"),
        TrendDirection::Down => ("↓ caindo", "status-ok"),
        TrendDirection::Stable => ("→ estável", "hint"),
    };
    rsx! {
        div { class: "budget-category-row",
            div { class: "budget-category-label",
                span { "{habit.category_name}" }
                span { "R$ {format_brl(habit.current_month_amount)} (média R$ {format_brl(habit.average_amount)})" }
            }
            p { class: "{trend_class}", "{trend_label}" }
        }
    }
}

#[component]
fn RecurringPatternCard(pattern: RecurringPatternResponse) -> Element {
    rsx! {
        div { class: "card goal-card",
            div { class: "budget-category-label",
                span { "{pattern.description}" }
                span { "R$ {format_brl(pattern.average_amount)}" }
            }
            p { class: "hint",
                "{pattern.occurrences} ocorrências, normalmente por volta do dia {pattern.typical_day_of_month}"
            }
            FeedbackButtons {
                subject_type: "recurring_pattern".to_string(),
                subject_key: format!("recurring:{}", pattern.description),
            }
        }
    }
}

#[component]
fn FeedbackButtons(subject_type: String, subject_key: String) -> Element {
    let api = use_context::<ApiState>();
    let mut submitted = use_signal(|| None::<FeedbackRating>);
    let mut error = use_signal(|| None::<String>);

    let subject_type_helpful = subject_type.clone();
    let subject_key_helpful = subject_key.clone();
    let send_helpful = move |_| {
        let api = api.clone();
        let subject_type = subject_type_helpful.clone();
        let subject_key = subject_key_helpful.clone();
        spawn(async move {
            error.set(None);
            let result = api
                .client()
                .submit_feedback(&FeedbackCreateRequest {
                    subject_type,
                    subject_key,
                    rating: FeedbackRating::Helpful,
                    comment: None,
                })
                .await;
            match result {
                Ok(_) => submitted.set(Some(FeedbackRating::Helpful)),
                Err(err) => error.set(Some(err.to_string())),
            }
        });
    };

    let send_not_helpful = move |_| {
        let api = api.clone();
        let subject_type = subject_type.clone();
        let subject_key = subject_key.clone();
        spawn(async move {
            error.set(None);
            let result = api
                .client()
                .submit_feedback(&FeedbackCreateRequest {
                    subject_type,
                    subject_key,
                    rating: FeedbackRating::NotHelpful,
                    comment: None,
                })
                .await;
            match result {
                Ok(_) => submitted.set(Some(FeedbackRating::NotHelpful)),
                Err(err) => error.set(Some(err.to_string())),
            }
        });
    };

    rsx! {
        div { class: "form-row",
            if let Some(rating) = submitted() {
                span { class: "hint",
                    {if rating == FeedbackRating::Helpful { "Obrigado pelo feedback!" } else { "Obrigado, vamos melhorar isso." }}
                }
            } else {
                button { r#type: "button", class: "link-button", onclick: send_helpful, "Útil" }
                button { r#type: "button", class: "link-button", onclick: send_not_helpful, "Não útil" }
                if let Some(message) = error() {
                    span { class: "error", role: "alert", "{message}" }
                }
            }
        }
    }
}
