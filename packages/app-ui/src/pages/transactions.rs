use app_core::types::{
    AccountResponse, AccountType, CategoryCreateRequest, CategoryKind, CategoryResponse, ExpenseCreateRequest,
    IncomeCreateRequest, TransactionKind, TransactionResponse, TransactionUpdateRequest, TransferCreateRequest,
};
use chrono::{Datelike, Local};
use dioxus::prelude::*;
use rust_decimal::Decimal;
use uuid::Uuid;

use crate::api_state::ApiState;
use crate::money::{format_brl, parse_brl};

#[derive(Clone, Copy, PartialEq)]
enum FilterTab {
    All,
    Income,
    Expense,
    Transfer,
    Unreconciled,
}

#[component]
pub fn TransactionsPage() -> Element {
    let api = use_context::<ApiState>();
    let mut refresh = use_signal(|| 0u32);
    let mut categories_refresh = use_signal(|| 0u32);
    let mut filter = use_signal(|| FilterTab::All);

    let accounts = use_resource(move || {
        let api = api.clone();
        async move { api.client().list_accounts().await }
    });

    let categories = use_resource(move || {
        let api = api.clone();
        let _ = categories_refresh();
        async move { api.client().list_categories().await }
    });

    let transactions = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().list_transactions().await }
    });

    rsx! {
        div { class: "page",
            h2 { "Transações" }

            {match &*transactions.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro ao carregar: {err}" } },
                Some(Ok(list)) => rsx! { TransactionsSummary { transactions: list.clone() } },
            }}

            {match (&*accounts.read(), &*categories.read()) {
                (Some(Err(err)), _) => rsx! { p { class: "error", "Erro ao carregar contas: {err}" } },
                (_, Some(Err(err))) => rsx! { p { class: "error", "Erro ao carregar categorias: {err}" } },
                (Some(Ok(account_list)), Some(Ok(category_list))) => rsx! {
                    TransactionForm {
                        accounts: account_list.clone(),
                        categories: category_list.clone(),
                        on_created: move |_| refresh.set(refresh() + 1),
                        on_category_created: move |_| categories_refresh.set(categories_refresh() + 1),
                    }
                },
                _ => rsx! { p { "Carregando formulário..." } },
            }}

            h3 { "Histórico" }
            div { class: "form-row",
                FilterButton { label: "Todas", active: filter() == FilterTab::All, onclick: move |_| filter.set(FilterTab::All) }
                FilterButton { label: "Receitas", active: filter() == FilterTab::Income, onclick: move |_| filter.set(FilterTab::Income) }
                FilterButton { label: "Despesas", active: filter() == FilterTab::Expense, onclick: move |_| filter.set(FilterTab::Expense) }
                FilterButton { label: "Transferências", active: filter() == FilterTab::Transfer, onclick: move |_| filter.set(FilterTab::Transfer) }
                FilterButton { label: "A conciliar", active: filter() == FilterTab::Unreconciled, onclick: move |_| filter.set(FilterTab::Unreconciled) }
            }
            {match &*transactions.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro ao carregar: {err}" } },
                Some(Ok(list)) => rsx! {
                    TransactionsTable {
                        transactions: list.clone(),
                        filter: filter(),
                        on_changed: move |_| refresh.set(refresh() + 1),
                    }
                },
            }}
        }
    }
}

fn cash_accounts(accounts: &[AccountResponse]) -> Vec<AccountResponse> {
    accounts
        .iter()
        .filter(|a| matches!(a.kind, AccountType::Asset | AccountType::Liability))
        .cloned()
        .collect()
}

fn accounts_of_kind(accounts: &[AccountResponse], kind: AccountType) -> Vec<AccountResponse> {
    accounts.iter().filter(|a| a.kind == kind).cloned().collect()
}

/// Para cada tipo de lançamento, "conta 1" (origem) e "conta 2" (destino) têm
/// papéis diferentes — misturar os tipos errados gera um lançamento contábil
/// que se anula e aparece com valor zero, por isso as listas são filtradas.
fn from_account_options(kind: &str, accounts: &[AccountResponse]) -> Vec<AccountResponse> {
    match kind {
        "income" => accounts_of_kind(accounts, AccountType::Income),
        _ => cash_accounts(accounts),
    }
}

fn to_account_options(kind: &str, accounts: &[AccountResponse]) -> Vec<AccountResponse> {
    match kind {
        "expense" => accounts_of_kind(accounts, AccountType::Expense),
        _ => cash_accounts(accounts),
    }
}

fn from_account_label(kind: &str) -> &'static str {
    match kind {
        "income" => "Conta de receita (contábil)",
        _ => "Pago com",
    }
}

fn to_account_label(kind: &str) -> &'static str {
    match kind {
        "expense" => "Conta de despesa (contábil)",
        _ => "Conta de destino",
    }
}

/// B10 (ponto 2): o cadastro cria uma única conta de despesa/receita
/// "interna" (ver IdentityService._bootstrap_default_ledger) que o usuário
/// nunca precisa ver nem escolher — esconder o seletor quando só existe essa
/// (o valor já foi pré-selecionado sozinho). Com MAIS de uma (uso avançado)
/// ou ZERO (nenhuma cadastrada, precisa do aviso "Nenhuma conta disponível"
/// para o usuário saber que precisa criar uma), continua mostrando.
fn is_single_implicit_account(options: &[AccountResponse]) -> bool {
    options.len() == 1
}

#[component]
fn FilterButton(label: String, active: bool, onclick: EventHandler<()>) -> Element {
    rsx! {
        button {
            class: if active { "sidebar-link active" } else { "sidebar-link" },
            onclick: move |_| onclick.call(()),
            "{label}"
        }
    }
}

#[component]
fn TransactionsSummary(transactions: Vec<TransactionResponse>) -> Element {
    let today = Local::now().date_naive();
    let (year, month) = (today.year(), today.month());

    let this_month = transactions.iter().filter(|t| t.occurred_on.year() == year && t.occurred_on.month() == month);

    let income: Decimal = this_month.clone().filter(|t| t.kind == TransactionKind::Income).map(|t| t.amount).sum();
    let expense: Decimal = this_month.clone().filter(|t| t.kind == TransactionKind::Expense).map(|t| t.amount).sum();
    let transfers: Decimal = this_month.filter(|t| t.kind == TransactionKind::Transfer).map(|t| t.amount).sum();

    rsx! {
        div { class: "summary-cards",
            div { class: "card",
                p { class: "card-label", "Receitas" }
                p { class: "amount positive", "+ R$ {format_brl(income)}" }
            }
            div { class: "card",
                p { class: "card-label", "Despesas" }
                p { class: "amount negative", "– R$ {format_brl(expense)}" }
            }
            div { class: "card",
                p { class: "card-label", "Transferências" }
                p { class: "amount", "R$ {format_brl(transfers)}" }
                p { class: "hint", "Não contam como receita nem despesa" }
            }
        }
    }
}

#[component]
fn TransactionsTable(
    transactions: Vec<TransactionResponse>,
    filter: FilterTab,
    on_changed: EventHandler<()>,
) -> Element {
    let filtered: Vec<&TransactionResponse> = transactions
        .iter()
        .filter(|t| match filter {
            FilterTab::All => true,
            FilterTab::Income => t.kind == TransactionKind::Income,
            FilterTab::Expense => t.kind == TransactionKind::Expense,
            FilterTab::Transfer => t.kind == TransactionKind::Transfer,
            FilterTab::Unreconciled => !t.is_reconciled,
        })
        .collect();

    if filtered.is_empty() {
        return rsx! { p { "Nenhuma transação nesse filtro." } };
    }

    rsx! {
        table { class: "transactions-table",
            thead {
                tr {
                    th { "Data" }
                    th { "Descrição" }
                    th { "Categoria" }
                    th { "Conta" }
                    th { "Status" }
                    th { "Valor" }
                    th { "Ações" }
                }
            }
            tbody {
                for transaction in filtered.iter() {
                    TransactionRow {
                        key: "{transaction.id}",
                        transaction: (*transaction).clone(),
                        on_changed,
                    }
                }
            }
        }
    }
}

#[component]
fn TransactionRow(transaction: TransactionResponse, on_changed: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut is_editing = use_signal(|| false);
    let mut confirming_delete = use_signal(|| false);
    let mut error = use_signal(|| None::<String>);
    let mut is_deleting = use_signal(|| false);
    let sign = match transaction.kind {
        TransactionKind::Income => "+",
        TransactionKind::Expense => "-",
        TransactionKind::Transfer => "",
    };
    let amount_class = match transaction.kind {
        TransactionKind::Income => "positive",
        TransactionKind::Expense => "negative",
        TransactionKind::Transfer => "",
    };

    let do_reconcile = {
        let transaction_id = transaction.id;
        move |_| {
            let api = api.clone();
            spawn(async move {
                error.set(None);
                match api.client().reconcile_transaction(transaction_id).await {
                    Ok(_) => on_changed.call(()),
                    Err(err) => error.set(Some(err.to_string())),
                }
            });
        }
    };

    // A19: única forma de voltar a editar/excluir uma transação conciliada
    // — editar/excluir sem desfazer a conciliação primeiro agora é
    // recusado pelo backend (ver TransactionService.update_transaction/
    // delete_transaction), então a tela precisa oferecer esse passo.
    let do_unreconcile = {
        let transaction_id = transaction.id;
        move |_| {
            let api = api.clone();
            spawn(async move {
                error.set(None);
                match api.client().unreconcile_transaction(transaction_id).await {
                    Ok(_) => on_changed.call(()),
                    Err(err) => error.set(Some(err.to_string())),
                }
            });
        }
    };

    let delete_transaction = {
        let api = api.clone();
        let transaction_id = transaction.id;
        move |_| {
            if is_deleting() {
                return;
            }
            let api = api.clone();
            spawn(async move {
                is_deleting.set(true);
                error.set(None);
                match api.delete_transaction(transaction_id).await {
                    Ok(()) => on_changed.call(()),
                    Err(err) => {
                        confirming_delete.set(false);
                        error.set(Some(err.to_string()));
                    }
                }
                is_deleting.set(false);
            });
        }
    };

    if is_editing() {
        return rsx! {
            tr {
                td { colspan: "7",
                    TransactionEditForm {
                        transaction: transaction.clone(),
                        on_saved: move |_| {
                            is_editing.set(false);
                            on_changed.call(());
                        },
                        on_cancel: move |_| is_editing.set(false),
                    }
                }
            }
        };
    }

    rsx! {
        tr {
            td { "data-label": "Data", "{transaction.occurred_on.format(\"%d/%m\")}" }
            td { "data-label": "Descrição", "{transaction.description}" }
            td { "data-label": "Categoria", {transaction.category_name.clone().unwrap_or_else(|| "—".to_string())} }
            td { "data-label": "Conta", "{transaction.account_label}" }
            td { "data-label": "Status",
                if transaction.is_reconciled {
                    span { class: "status-ok", "Confirmada" }
                    button { class: "link", onclick: do_unreconcile, "Desfazer" }
                } else {
                    button { class: "link", onclick: do_reconcile, "Conciliar" }
                }
            }
            td { "data-label": "Valor", class: "{amount_class}", "{sign} R$ {format_brl(transaction.amount)}" }
            td { "data-label": "Ações",
                if transaction.is_reconciled {
                    span { class: "hint", "Desfaça a conciliação para editar ou excluir." }
                } else {
                    button { class: "link", disabled: is_deleting(), onclick: move |_| is_editing.set(true), "Editar" }
                    if confirming_delete() {
                        button { class: "link error", disabled: is_deleting(), onclick: delete_transaction, "Confirmar" }
                        button { class: "link", disabled: is_deleting(), onclick: move |_| confirming_delete.set(false), "Voltar" }
                    } else {
                        button { class: "link error", disabled: is_deleting(), onclick: move |_| confirming_delete.set(true), "Excluir" }
                    }
                }
                if let Some(message) = error() {
                    p { class: "error", "{message}" }
                }
            }
        }
    }
}

#[component]
fn TransactionEditForm(
    transaction: TransactionResponse,
    on_saved: EventHandler<()>,
    on_cancel: EventHandler<()>,
) -> Element {
    let api = use_context::<ApiState>();
    let mut description = use_signal(|| transaction.description.clone());
    let mut amount = use_signal(|| transaction.amount.to_string());
    let mut occurred_on = use_signal(|| transaction.occurred_on.to_string());
    let mut error = use_signal(|| None::<String>);
    let mut is_saving = use_signal(|| false);

    let submit = move |event: FormEvent| {
        event.prevent_default();
        let api = api.clone();
        let transaction_id = transaction.id;
        let description_value = description();
        let amount_value = amount();
        let occurred_on_value = occurred_on();
        spawn(async move {
            let Some(amount_decimal) = parse_brl(&amount_value) else {
                error.set(Some("Valor inválido.".to_string()));
                return;
            };
            let Ok(occurred_on_date) = chrono::NaiveDate::parse_from_str(&occurred_on_value, "%Y-%m-%d")
            else {
                error.set(Some("Data inválida.".to_string()));
                return;
            };
            is_saving.set(true);
            error.set(None);
            let payload = TransactionUpdateRequest {
                description: Some(description_value),
                occurred_on: Some(occurred_on_date),
                amount: Some(amount_decimal),
                category_id: None,
                clear_category: false,
            };
            match api.update_transaction(transaction_id, &payload).await {
                Ok(()) => on_saved.call(()),
                Err(err) => error.set(Some(err.to_string())),
            }
            is_saving.set(false);
        });
    };

    rsx! {
        form { onsubmit: submit, class: "form-row",
            label { r#for: "edit-tx-description", class: "visually-hidden", "Descrição" }
            input {
                id: "edit-tx-description",
                value: "{description}",
                oninput: move |event| description.set(event.value()),
            }
            label { r#for: "edit-tx-amount", class: "visually-hidden", "Valor" }
            input {
                id: "edit-tx-amount",
                inputmode: "decimal",
                value: "{amount}",
                oninput: move |event| amount.set(event.value()),
            }
            if let Some(parsed) = parse_brl(&amount()) {
                span { class: "field-hint", "= R$ {format_brl(parsed)}" }
            }
            label { r#for: "edit-tx-date", class: "visually-hidden", "Data" }
            input {
                id: "edit-tx-date",
                r#type: "date",
                value: "{occurred_on}",
                oninput: move |event| occurred_on.set(event.value()),
            }
            button { r#type: "submit", disabled: is_saving(), "Salvar" }
            button { r#type: "button", onclick: move |_| on_cancel.call(()), "Cancelar" }
        }
        if let Some(message) = error() {
            p { class: "error", role: "alert", "{message}" }
        }
    }
}

#[component]
fn TransactionForm(
    accounts: Vec<AccountResponse>,
    categories: Vec<CategoryResponse>,
    on_created: EventHandler<()>,
    on_category_created: EventHandler<()>,
) -> Element {
    let api = use_context::<ApiState>();
    let mut description = use_signal(String::new);
    let mut amount = use_signal(String::new);
    let mut from_account = use_signal({
        let accounts = accounts.clone();
        move || from_account_options("expense", &accounts).first().map(|a| a.id)
    });
    let mut to_account = use_signal({
        let accounts = accounts.clone();
        move || to_account_options("expense", &accounts).first().map(|a| a.id)
    });
    let mut category_id = use_signal(|| None::<Uuid>);
    let mut new_category_name = use_signal(String::new);
    let mut occurred_on = use_signal(|| Local::now().date_naive());
    let mut kind = use_signal(|| "expense".to_string());
    let mut error = use_signal(|| None::<String>);
    let mut suggested_category = use_signal(|| None::<(Uuid, String, f64)>);
    let mut is_loading = use_signal(|| false);

    let category_options = categories.clone();

    // A18: liga `is_loading` ANTES do `spawn` (síncrono, no mesmo clique) —
    // sem isso, um duplo clique dispara dois `spawn`s antes do primeiro
    // `await` sequer rodar, e os dois chegam a registrar a transação.
    let submit = move |event: FormEvent| {
        event.prevent_default();
        if is_loading() {
            return;
        }
        is_loading.set(true);
        let api = api.clone();
        let description_value = description();
        let amount_value = amount();
        let kind_value = kind();
        let from_value = from_account();
        let to_value = to_account();
        let category_value = category_id();
        let occurred_on_value = occurred_on();

        spawn(async move {
            error.set(None);

            let Some(amount_decimal) = parse_brl(&amount_value) else {
                error.set(Some("Valor inválido.".to_string()));
                is_loading.set(false);
                return;
            };
            let (Some(from_id), Some(to_id)) = (from_value, to_value) else {
                error.set(Some("Selecione as contas.".to_string()));
                is_loading.set(false);
                return;
            };

            let occurred_on = occurred_on_value;
            let client = api.client();

            let result = match kind_value.as_str() {
                "income" => client
                    .record_income(&IncomeCreateRequest {
                        description: description_value.clone(),
                        occurred_on,
                        amount: amount_decimal,
                        to_account_id: to_id,
                        income_account_id: from_id,
                        category_id: category_value,
                        currency: "BRL".to_string(),
                    })
                    .await
                    .map(|_| ()),
                "transfer" => client
                    .record_transfer(&TransferCreateRequest {
                        description: description_value.clone(),
                        occurred_on,
                        amount: amount_decimal,
                        from_account_id: from_id,
                        to_account_id: to_id,
                        currency: "BRL".to_string(),
                    })
                    .await
                    .map(|_| ()),
                _ => client
                    .record_expense(&ExpenseCreateRequest {
                        description: description_value.clone(),
                        occurred_on,
                        amount: amount_decimal,
                        from_account_id: from_id,
                        expense_account_id: to_id,
                        category_id: category_value,
                        currency: "BRL".to_string(),
                    })
                    .await
                    .map(|_| ()),
            };

            match result {
                Ok(()) => {
                    description.set(String::new());
                    amount.set(String::new());
                    category_id.set(None);
                    suggested_category.set(None);
                    on_created.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    let check_suggestion = move |_| {
        let api = api.clone();
        let description_value = description();
        if description_value.trim().is_empty() {
            return;
        }
        spawn(async move {
            match api.client().suggest_category(&description_value).await {
                Ok(Some(suggestion)) => {
                    suggested_category.set(Some((
                        suggestion.category_id,
                        suggestion.category_name,
                        suggestion.confidence,
                    )));
                }
                _ => suggested_category.set(None),
            }
        });
    };

    let create_category = move |_| {
        let api = api.clone();
        let name = new_category_name();
        let kind_value = kind();
        if name.trim().is_empty() {
            return;
        }
        spawn(async move {
            let category_kind = if kind_value == "income" {
                CategoryKind::Income
            } else {
                CategoryKind::Expense
            };
            match api.client().create_category(&CategoryCreateRequest { name, kind: category_kind }).await {
                Ok(created) => {
                    new_category_name.set(String::new());
                    // U4: seleciona a categoria recém-criada — sem isso, ela
                    // aparecia na lista, mas o lançamento em andamento
                    // continuava "Sem categoria" até o usuário escolhê-la de novo.
                    category_id.set(Some(created.id));
                    on_category_created.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
        });
    };

    let kind_value = kind();
    let shows_category = kind_value != "transfer";
    let relevant_categories: Vec<CategoryResponse> = category_options
        .into_iter()
        .filter(|c| match kind_value.as_str() {
            "income" => c.kind == CategoryKind::Income,
            _ => c.kind == CategoryKind::Expense,
        })
        .collect();
    let relevant_from_accounts = from_account_options(&kind_value, &accounts);
    let relevant_to_accounts = to_account_options(&kind_value, &accounts);
    let show_from_field = !(kind_value == "income" && is_single_implicit_account(&relevant_from_accounts));
    let show_to_field = !(kind_value == "expense" && is_single_implicit_account(&relevant_to_accounts));

    rsx! {
        div { class: "card",
            h3 { "+ Nova transação" }
            form { onsubmit: submit, class: "form-row transaction-form-row",
                div { class: "field",
                    span { class: "field-label", "Tipo" }
                    select {
                        onchange: {
                            let accounts = accounts.clone();
                            move |event| {
                                let new_kind = event.value();
                                from_account.set(from_account_options(&new_kind, &accounts).first().map(|a| a.id));
                                to_account.set(to_account_options(&new_kind, &accounts).first().map(|a| a.id));
                                category_id.set(None);
                                kind.set(new_kind);
                            }
                        },
                        option { value: "expense", "Despesa" }
                        option { value: "income", "Receita" }
                        option { value: "transfer", "Transferência" }
                    }
                }
                div { class: "field",
                    label { r#for: "new-tx-description", class: "field-label", "Descrição" }
                    input {
                        id: "new-tx-description",
                        placeholder: "Descrição",
                        value: "{description}",
                        oninput: move |event| description.set(event.value()),
                        onblur: check_suggestion,
                    }
                }
                div { class: "field",
                    label { r#for: "new-tx-amount", class: "field-label", "Valor" }
                    input {
                        id: "new-tx-amount",
                        inputmode: "decimal",
                        placeholder: "Valor",
                        value: "{amount}",
                        oninput: move |event| amount.set(event.value()),
                    }
                    if let Some(parsed) = parse_brl(&amount()) {
                        span { class: "field-hint", "= R$ {format_brl(parsed)}" }
                    }
                }
                div { class: "field",
                    label { r#for: "new-tx-date", class: "field-label", "Data" }
                    input {
                        id: "new-tx-date",
                        r#type: "date",
                        value: "{occurred_on().format(\"%Y-%m-%d\")}",
                        oninput: move |event| {
                            if let Ok(parsed) = chrono::NaiveDate::parse_from_str(&event.value(), "%Y-%m-%d") {
                                occurred_on.set(parsed);
                            }
                        },
                    }
                    button {
                        r#type: "button",
                        class: "link",
                        onclick: move |_| occurred_on.set(Local::now().date_naive()),
                        "Hoje",
                    }
                    button {
                        r#type: "button",
                        class: "link",
                        onclick: move |_| occurred_on.set(Local::now().date_naive() - chrono::Duration::days(1)),
                        "Ontem",
                    }
                }
                if show_from_field {
                    div { class: "field",
                        span { class: "field-label", "{from_account_label(&kind_value)}" }
                        select {
                            key: "from-{kind_value}",
                            onchange: move |event| from_account.set(Uuid::parse_str(&event.value()).ok()),
                            if relevant_from_accounts.is_empty() {
                                option { value: "", "Nenhuma conta disponível" }
                            }
                            for account in relevant_from_accounts.iter() {
                                option {
                                    value: "{account.id}",
                                    selected: from_account() == Some(account.id),
                                    "{account.name}",
                                }
                            }
                        }
                    }
                }
                if show_to_field {
                    div { class: "field",
                        span { class: "field-label", "{to_account_label(&kind_value)}" }
                        select {
                            key: "to-{kind_value}",
                            onchange: move |event| to_account.set(Uuid::parse_str(&event.value()).ok()),
                            if relevant_to_accounts.is_empty() {
                                option { value: "", "Nenhuma conta disponível" }
                            }
                            for account in relevant_to_accounts.iter() {
                                option {
                                    value: "{account.id}",
                                    selected: to_account() == Some(account.id),
                                    "{account.name}",
                                }
                            }
                        }
                    }
                }
                button { r#type: "submit", disabled: is_loading(), "Registrar" }
            }
            if shows_category {
                div { class: "form-row",
                    div { class: "field",
                        label { r#for: "new-tx-category", class: "field-label", "Categoria" }
                        select {
                            id: "new-tx-category",
                            onchange: move |event| category_id.set(Uuid::parse_str(&event.value()).ok()),
                            option { value: "", selected: category_id().is_none(), "Sem categoria" }
                            for category in relevant_categories.iter() {
                                option {
                                    value: "{category.id}",
                                    selected: category_id() == Some(category.id),
                                    "{category.name}",
                                }
                            }
                        }
                    }
                    input {
                        placeholder: "Nova categoria",
                        value: "{new_category_name}",
                        oninput: move |event| new_category_name.set(event.value()),
                    }
                    button { r#type: "button", onclick: create_category, "+ Categoria" }
                }
                if let Some((suggested_id, name, confidence)) = suggested_category() {
                    button {
                        r#type: "button",
                        class: "link",
                        disabled: category_id() == Some(suggested_id),
                        onclick: move |_| category_id.set(Some(suggested_id)),
                        "Usar {name} ({(confidence * 100.0) as i32}% de confiança)",
                    }
                }
            }
            p { class: "hint",
                "As contas disponíveis em cada campo mudam conforme o tipo de lançamento, para evitar escolher combinações inválidas."
            }
            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}
