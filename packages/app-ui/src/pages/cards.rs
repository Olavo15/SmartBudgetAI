use app_core::types::{
    AccountResponse, AllocationRequest, CardCreateRequest, CardInstallmentResponse, CardOverviewResponse,
    CardPurchaseCreateRequest, CardResponse, CardUpdateRequest, CategoryKind, CategoryResponse,
    PaymentCreateRequest, PaymentTargetType,
};
use chrono::{Local, NaiveDate};
use dioxus::prelude::*;
use rust_decimal::Decimal;
use uuid::Uuid;

use crate::api_state::ApiState;
use crate::money::{format_brl, parse_brl};

#[component]
pub fn CardsPage() -> Element {
    let api = use_context::<ApiState>();
    let mut refresh = use_signal(|| 0u32);
    let mut selected_card = use_signal(|| None::<Uuid>);

    let cards = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().list_cards().await }
    });

    rsx! {
        div { class: "page",
            div { class: "card-header-row",
                h2 { "Cartões" }
            }
            {match &*cards.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(list)) if list.is_empty() => rsx! {
                    NewCardForm { on_created: move |_| refresh.set(refresh() + 1) }
                },
                Some(Ok(list)) => {
                    let Some(first_card) = list.first() else {
                        return rsx! { NewCardForm { on_created: move |_| refresh.set(refresh() + 1) } };
                    };
                    // U13: se o cartão selecionado foi excluído (ou ainda
                    // não existia na primeira carga), cai para o primeiro
                    // da lista atual em vez de continuar tentando mostrar
                    // um `card_id` que não existe mais — sem isto, excluir
                    // o cartão aberto deixava a aba selecionada visível e
                    // o detalhe mostrando "Erro: Cartão não encontrado.".
                    let active_id = selected_card()
                        .filter(|id| list.iter().any(|c| c.id == *id))
                        .unwrap_or(first_card.id);
                    rsx! {
                        div { class: "form-row",
                            for card in list.iter() {
                                button {
                                    class: if card.id == active_id { "sidebar-link active" } else { "sidebar-link" },
                                    onclick: {
                                        let card_id = card.id;
                                        move |_| selected_card.set(Some(card_id))
                                    },
                                    "{card.name}"
                                }
                            }
                        }
                        // `key` só é respeitado pelo Dioxus quando o nó é o
                        // primeiro de um bloco repetido — por isso o laço de
                        // um item só, em vez de só um `key` direto (que o
                        // Dioxus ignora com aviso de depreciação fora de
                        // lista). Sem forçar a remontagem, `use_resource`
                        // dentro de `CardDetail` não reexecuta ao trocar de
                        // cartão, porque `card_id` é um valor comum (não um
                        // Signal) e o hook só reage a leituras de Signal; a
                        // tela ficava mostrando a fatura/compras do cartão
                        // anterior (e "Nova compra" submetia contra o
                        // cartão errado).
                        for id in [active_id] {
                            CardDetail { key: "{id}", card_id: id, refresh_signal: refresh }
                        }
                        h3 { "Adicionar outro cartão" }
                        NewCardForm { on_created: move |_| refresh.set(refresh() + 1) }
                    }
                }
            }}
        }
    }
}

#[component]
fn NewCardForm(on_created: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let accounts = use_resource(move || {
        let api = api.clone();
        async move { api.client().list_accounts().await }
    });

    rsx! {
        {match &*accounts.read() {
            None => rsx! { p { "Carregando contas..." } },
            Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
            Some(Ok(list)) => rsx! { NewCardFormInner { accounts: list.clone(), on_created } },
        }}
    }
}

#[component]
fn NewCardFormInner(accounts: Vec<AccountResponse>, on_created: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut name = use_signal(String::new);
    let mut credit_limit = use_signal(String::new);
    let mut closing_day = use_signal(|| "10".to_string());
    let mut due_day = use_signal(|| "18".to_string());
    let liability_accounts: Vec<AccountResponse> = accounts
        .iter()
        .filter(|a| a.kind == app_core::types::AccountType::Liability)
        .cloned()
        .collect();
    let mut liability_account_id = use_signal({
        let liability_accounts = liability_accounts.clone();
        // B3: pré-selecionar a primeira conta de QUALQUER tipo (o
        // comportamento antigo) permitia vincular o cartão a um ativo —
        // toda compra passava a debitar essa conta na hora, e o passivo do
        // cartão nunca saía de zero. Agora só contas de passivo entram na
        // lista e no valor padrão.
        move || liability_accounts.first().map(|a| a.id)
    });
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    // A18: liga `is_loading` antes do `spawn` — um duplo clique não pode
    // disparar duas chamadas de criação de cartão.
    let submit = move |event: FormEvent| {
        event.prevent_default();
        if is_loading() {
            return;
        }
        let api = api.clone();
        let name_value = name();
        let limit_value = credit_limit();
        let closing_value = closing_day();
        let due_value = due_day();
        let Some(liability_id) = liability_account_id() else {
            error.set(Some("Cadastre uma conta de passivo para o cartão primeiro.".to_string()));
            return;
        };
        is_loading.set(true);
        spawn(async move {
            error.set(None);
            let Some(limit_decimal) = parse_brl(&limit_value) else {
                error.set(Some("Valores inválidos.".to_string()));
                is_loading.set(false);
                return;
            };
            let (Ok(closing_int), Ok(due_int)) = (closing_value.parse::<i32>(), due_value.parse::<i32>()) else {
                error.set(Some("Valores inválidos.".to_string()));
                is_loading.set(false);
                return;
            };
            let result = api
                .client()
                .create_card(&CardCreateRequest {
                    name: name_value,
                    credit_limit: limit_decimal,
                    closing_day: closing_int,
                    due_day: due_int,
                    liability_account_id: liability_id,
                })
                .await;
            match result {
                Ok(_) => {
                    name.set(String::new());
                    credit_limit.set(String::new());
                    on_created.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    rsx! {
        form { onsubmit: submit, class: "form-row",
            label { r#for: "new-card-name", class: "visually-hidden", "Nome do cartão" }
            input {
                id: "new-card-name",
                placeholder: "Nome do cartão",
                value: "{name}",
                oninput: move |event| name.set(event.value()),
            }
            label { r#for: "new-card-limit", class: "visually-hidden", "Limite" }
            input {
                id: "new-card-limit",
                inputmode: "decimal",
                placeholder: "Limite",
                value: "{credit_limit}",
                oninput: move |event| credit_limit.set(event.value()),
            }
            if let Some(parsed) = parse_brl(&credit_limit()) {
                span { class: "field-hint", "= R$ {format_brl(parsed)}" }
            }
            label { r#for: "card-closing-day", class: "visually-hidden", "Dia de fechamento" }
            input {
                id: "card-closing-day",
                r#type: "number",
                min: "1",
                max: "28",
                placeholder: "Dia de fechamento (1-28)",
                value: "{closing_day}",
                oninput: move |event| closing_day.set(event.value()),
            }
            label { r#for: "card-due-day", class: "visually-hidden", "Dia de vencimento" }
            input {
                id: "card-due-day",
                r#type: "number",
                min: "1",
                max: "28",
                placeholder: "Dia de vencimento (1-28)",
                value: "{due_day}",
                oninput: move |event| due_day.set(event.value()),
            }
            label { r#for: "new-card-liability", class: "visually-hidden", "Conta de passivo (fatura do cartão)" }
            select {
                id: "new-card-liability",
                onchange: move |event| liability_account_id.set(Uuid::parse_str(&event.value()).ok()),
                if liability_accounts.is_empty() {
                    option { value: "", "Nenhuma conta de passivo disponível" }
                }
                for account in liability_accounts.iter() {
                    option { value: "{account.id}", "{account.name}" }
                }
            }
            button { r#type: "submit", disabled: is_loading(), "+ Cartão" }
        }
        if let Some(message) = error() {
            p { class: "error", role: "alert", "{message}" }
        }
    }
}

#[component]
fn CardDetail(card_id: Uuid, refresh_signal: Signal<u32>) -> Element {
    let api = use_context::<ApiState>();
    let mut local_refresh = use_signal(|| 0u32);

    let overview = use_resource(move || {
        let api = api.clone();
        let _ = refresh_signal();
        let _ = local_refresh();
        async move { api.client().card_overview(card_id).await }
    });

    rsx! {
        {match &*overview.read() {
            None => rsx! { p { "Carregando cartão..." } },
            Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
            Some(Ok(data)) => rsx! {
                CardOverviewView {
                    overview: data.clone(),
                    refresh_token: local_refresh(),
                    // U13: renomear/excluir/arquivar um cartão só atualizava
                    // este detalhe (`local_refresh`) — a aba lá em cima, que
                    // lê o nome da lista carregada por `CardsPage`, nunca
                    // era avisada e continuava mostrando o nome antigo (ou
                    // o cartão já excluído).
                    on_changed: move |_| {
                        local_refresh.set(local_refresh() + 1);
                        refresh_signal.set(refresh_signal() + 1);
                    },
                }
            },
        }}
    }
}

#[component]
fn CardOverviewView(overview: CardOverviewResponse, refresh_token: u32, on_changed: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let card = overview.card.clone();
    let limit_used_pct = if card.credit_limit > Decimal::ZERO {
        use rust_decimal::prelude::ToPrimitive;
        ((Decimal::from(100) - (overview.available_limit / card.credit_limit * Decimal::from(100)))
            .round())
        .to_i64()
        .unwrap_or(0)
        .clamp(0, 100)
    } else {
        0
    };

    let mut pay_error = use_signal(|| None::<String>);
    let mut pay_success = use_signal(|| false);
    let mut is_paying = use_signal(|| false);
    let mut is_editing_card = use_signal(|| false);
    let mut confirming_delete = use_signal(|| false);
    let mut manage_error = use_signal(|| None::<String>);
    let mut is_managing = use_signal(|| false);

    let delete_card = {
        let api = api.clone();
        let card_id = card.id;
        move |_| {
            if is_managing() {
                return;
            }
            let api = api.clone();
            spawn(async move {
                is_managing.set(true);
                manage_error.set(None);
                match api.delete_card(card_id).await {
                    Ok(()) => on_changed.call(()),
                    Err(err) => {
                        confirming_delete.set(false);
                        manage_error.set(Some(err.to_string()));
                    }
                }
                is_managing.set(false);
            });
        }
    };

    let mut archive_success = use_signal(|| None::<&'static str>);

    let toggle_archived = {
        let api = api.clone();
        let card_id = card.id;
        let next_active = !card.is_active;
        move |_| {
            if is_managing() {
                return;
            }
            let api = api.clone();
            spawn(async move {
                is_managing.set(true);
                manage_error.set(None);
                archive_success.set(None);
                let payload = CardUpdateRequest { is_active: Some(next_active), ..Default::default() };
                match api.update_card(card_id, &payload).await {
                    Ok(()) => {
                        archive_success.set(Some(if next_active {
                            "Cartão reativado."
                        } else {
                            "Cartão arquivado."
                        }));
                        on_changed.call(());
                    }
                    Err(err) => manage_error.set(Some(err.to_string())),
                }
                is_managing.set(false);
            });
        }
    };

    let pay_invoice = {
        let api = api.clone();
        let current_invoice = overview.current_invoice.clone();
        let outstanding = overview.current_invoice_outstanding;
        let liability_account_id = card.liability_account_id;
        move |(source_account_id, paid_on): (Uuid, NaiveDate)| {
            let api = api.clone();
            let Some(invoice) = current_invoice.clone() else { return };
            if is_paying() {
                return;
            }
            is_paying.set(true);
            pay_error.set(None);
            pay_success.set(false);
            spawn(async move {
                let result = api
                    .client()
                    .create_payment(&PaymentCreateRequest {
                        description: "Pagamento de fatura".to_string(),
                        paid_on,
                        source_account_id,
                        allocations: vec![AllocationRequest {
                            target_type: PaymentTargetType::Invoice,
                            target_id: invoice.id,
                            amount: outstanding,
                        }],
                        currency: "BRL".to_string(),
                    })
                    .await;
                is_paying.set(false);
                match result {
                    Ok(_) => {
                        pay_success.set(true);
                        on_changed.call(());
                    }
                    Err(err) => pay_error.set(Some(format!("Não foi possível pagar a fatura: {err}"))),
                }
            });
            let _ = liability_account_id;
        }
    };

    rsx! {
        div { class: "card cashflow-card",
            div { class: "card-header-row",
                strong { "{card.name}" }
                if !card.is_active {
                    span { class: "hint", " · Arquivado" }
                }
                div { class: "account-card-actions",
                    button {
                        disabled: is_managing(),
                        onclick: move |_| is_editing_card.set(!is_editing_card()),
                        "Editar cartão",
                    }
                    button { disabled: is_managing(), onclick: toggle_archived,
                        if card.is_active { "Arquivar" } else { "Reativar" }
                    }
                    if confirming_delete() {
                        span { class: "hint", "Excluir este cartão? " }
                        button { class: "error", disabled: is_managing(), onclick: delete_card, "Confirmar exclusão" }
                        button { disabled: is_managing(), onclick: move |_| confirming_delete.set(false), "Voltar" }
                    } else {
                        button { disabled: is_managing(), onclick: move |_| confirming_delete.set(true), "Excluir" }
                    }
                }
            }
            if let Some(message) = archive_success() {
                p { class: "success", "{message}" }
            }
            if is_editing_card() {
                CardEditForm {
                    card: card.clone(),
                    on_saved: move |_| {
                        is_editing_card.set(false);
                        on_changed.call(());
                    },
                }
            }
            if let Some(message) = manage_error() {
                p { class: "error", "{message}" }
            }
            if let Some(invoice) = &overview.current_invoice {
                p { class: "hint", "Fatura atual · fecha {invoice.closing_date.format(\"%d/%m\")}" }
                p { class: "amount", "R$ {format_brl(overview.current_invoice_outstanding)}" }
            } else {
                p { class: "hint", "Sem fatura em aberto" }
            }
            p { class: "hint", "Limite disponível R$ {format_brl(overview.available_limit)} de R$ {format_brl(card.credit_limit)}" }
            div { class: "progress-track",
                div { class: "progress-fill ok", style: "width: {limit_used_pct}%" }
            }
        }

        div { class: "summary-cards",
            div { class: "card",
                p { class: "card-label", "Vencimento" }
                p { class: "amount",
                    {overview.current_invoice.as_ref().map(|i| i.due_date.format("%d/%m").to_string()).unwrap_or_else(|| "—".to_string())}
                }
            }
            div { class: "card",
                p { class: "card-label", "Parcelas futuras" }
                p { class: "amount", "R$ {format_brl(overview.future_installments_total)}" }
            }
            div { class: "card",
                p { class: "card-label", "Próxima fatura" }
                p { class: "amount", "R$ {format_brl(overview.next_invoice_total)}" }
            }
        }

        NewPurchaseForm { card: card.clone(), on_created: move |_| on_changed.call(()) }

        if let Some(invoice) = overview.current_invoice.clone() {
            InvoiceInstallmentsList {
                // Inclui `refresh_token` na key: sem isso, registrar uma
                // nova compra na mesma fatura (invoice_id inalterado) não
                // atualizava esta lista, porque o `use_resource` interno só
                // reexecuta ao remontar o componente (via troca de key),
                // não por causa dos novos dados do componente pai.
                key: "{invoice.id}-{refresh_token}",
                invoice_id: invoice.id,
                title: "Compras na fatura atual".to_string(),
                on_reversed: move |_| on_changed.call(()),
            }
            PayInvoiceForm { on_pay: pay_invoice, pending: is_paying() }
        }
        // U13: fora do `if let Some(invoice)` acima de propósito — pagar a
        // ÚNICA fatura em aberto faz `overview.current_invoice` virar `None`
        // no mesmo refresh que mostraria a confirmação, e a mensagem
        // desaparecia junto com o bloco inteiro antes do usuário conseguir
        // vê-la.
        if let Some(message) = pay_error() {
            p { class: "error", role: "alert", "{message}" }
        }
        if pay_success() {
            p { class: "success", "Fatura paga com sucesso." }
        }
    }
}

#[component]
fn CardEditForm(card: CardResponse, on_saved: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut name = use_signal(|| card.name.clone());
    let mut credit_limit = use_signal(|| card.credit_limit.to_string());
    let mut closing_day = use_signal(|| card.closing_day.to_string());
    let mut due_day = use_signal(|| card.due_day.to_string());
    let mut error = use_signal(|| None::<String>);
    let mut is_saving = use_signal(|| false);

    let submit = move |event: FormEvent| {
        event.prevent_default();
        let api = api.clone();
        let card_id = card.id;
        let name_value = name();
        let limit_value = credit_limit();
        let closing_value = closing_day();
        let due_value = due_day();
        spawn(async move {
            let Some(limit_decimal) = parse_brl(&limit_value) else {
                error.set(Some("Valores inválidos.".to_string()));
                return;
            };
            let (Ok(closing_int), Ok(due_int)) = (closing_value.parse::<i32>(), due_value.parse::<i32>()) else {
                error.set(Some("Valores inválidos.".to_string()));
                return;
            };
            is_saving.set(true);
            error.set(None);
            let payload = CardUpdateRequest {
                name: Some(name_value),
                credit_limit: Some(limit_decimal),
                closing_day: Some(closing_int),
                due_day: Some(due_int),
                is_active: None,
            };
            match api.update_card(card_id, &payload).await {
                Ok(()) => on_saved.call(()),
                Err(err) => error.set(Some(err.to_string())),
            }
            is_saving.set(false);
        });
    };

    rsx! {
        form { onsubmit: submit, class: "form-row",
            label { r#for: "edit-card-name", class: "visually-hidden", "Nome do cartão" }
            input {
                id: "edit-card-name",
                value: "{name}",
                oninput: move |event| name.set(event.value()),
            }
            label { r#for: "edit-card-limit", class: "visually-hidden", "Limite" }
            input {
                id: "edit-card-limit",
                inputmode: "decimal",
                value: "{credit_limit}",
                oninput: move |event| credit_limit.set(event.value()),
            }
            if let Some(parsed) = parse_brl(&credit_limit()) {
                span { class: "field-hint", "= R$ {format_brl(parsed)}" }
            }
            label { r#for: "edit-card-closing", class: "visually-hidden", "Dia de fechamento" }
            input {
                id: "edit-card-closing",
                r#type: "number",
                min: "1",
                max: "28",
                value: "{closing_day}",
                oninput: move |event| closing_day.set(event.value()),
            }
            label { r#for: "edit-card-due", class: "visually-hidden", "Dia de vencimento" }
            input {
                id: "edit-card-due",
                r#type: "number",
                min: "1",
                max: "28",
                value: "{due_day}",
                oninput: move |event| due_day.set(event.value()),
            }
            button { r#type: "submit", disabled: is_saving(), "Salvar" }
        }
        if let Some(message) = error() {
            p { class: "error", role: "alert", "{message}" }
        }
    }
}

#[component]
fn PayInvoiceForm(on_pay: EventHandler<(Uuid, NaiveDate)>, pending: bool) -> Element {
    let api = use_context::<ApiState>();
    let accounts = use_resource(move || {
        let api = api.clone();
        async move { api.client().list_accounts().await }
    });
    let mut source_account = use_signal(|| None::<Uuid>);
    // BL-04: a data do pagamento ficava sempre fixa em hoje — quem registra
    // na segunda o que pagou na sexta gravava a data errada, sem volta.
    let mut paid_on = use_signal(|| Local::now().date_naive().to_string());

    rsx! {
        {match &*accounts.read() {
            Some(Ok(list)) if !list.is_empty() => {
                // B3: "Pagar fatura" oferecia as quatro contas do usuário,
                // inclusive o próprio passivo do cartão e contas de
                // receita/despesa — pagar com uma delas gera um lançamento
                // sem sentido econômico (o backend agora recusa, mas a
                // tela nem deveria oferecer a opção).
                let cash_accounts: Vec<AccountResponse> = list
                    .iter()
                    .filter(|a| a.kind == app_core::types::AccountType::Asset)
                    .cloned()
                    .collect();
                if source_account().is_none() {
                    source_account.set(cash_accounts.first().map(|a| a.id));
                }
                rsx! {
                    div { class: "form-row",
                        label { r#for: "pay-invoice-source", class: "visually-hidden", "Conta de origem do pagamento" }
                        select {
                            id: "pay-invoice-source",
                            onchange: move |event| source_account.set(Uuid::parse_str(&event.value()).ok()),
                            if cash_accounts.is_empty() {
                                option { value: "", "Nenhuma conta disponível" }
                            }
                            for account in cash_accounts.iter() {
                                option { value: "{account.id}", "{account.name}" }
                            }
                        }
                        label { r#for: "pay-invoice-date", class: "visually-hidden", "Data do pagamento" }
                        input {
                            id: "pay-invoice-date",
                            r#type: "date",
                            value: "{paid_on}",
                            oninput: move |event| paid_on.set(event.value()),
                        }
                        button {
                            class: "btn-accent",
                            disabled: pending,
                            onclick: move |_| {
                                let Some(account_id) = source_account() else { return };
                                let Ok(date) = NaiveDate::parse_from_str(&paid_on(), "%Y-%m-%d") else { return };
                                on_pay.call((account_id, date));
                            },
                            if pending { "Pagando..." } else { "Pagar fatura" },
                        }
                    }
                }
            }
            // U8: antes, qualquer caso fora de "contas carregadas e não
            // vazias" (ainda carregando, erro de rede, ou lista vazia)
            // fazia o botão "Pagar fatura" sumir em silêncio, sem explicar
            // por quê nem dar um jeito de tentar de novo.
            None => rsx! { p { "Carregando contas..." } },
            Some(Err(err)) => rsx! { p { class: "error", role: "alert", "Erro ao carregar contas: {err}" } },
            Some(Ok(_)) => rsx! { p { class: "hint", "Cadastre uma conta para poder pagar a fatura." } },
        }}
    }
}

#[component]
fn InvoiceInstallmentsList(invoice_id: Uuid, title: String, on_reversed: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut local_refresh = use_signal(|| 0u32);
    let installments = use_resource(move || {
        let api = api.clone();
        let _ = local_refresh();
        async move { api.client().list_invoice_installments(invoice_id).await }
    });

    rsx! {
        div { class: "card",
            h3 { "{title}" }
            {match &*installments.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(list)) if list.is_empty() => rsx! { p { "Nenhuma compra nesta fatura." } },
                Some(Ok(list)) => rsx! {
                    ul { class: "upcoming-list",
                        for item in list.iter() {
                            InstallmentRow {
                                key: "{item.id}",
                                item: item.clone(),
                                on_reversed: move |_| {
                                    local_refresh.set(local_refresh() + 1);
                                    on_reversed.call(());
                                },
                            }
                        }
                    }
                },
            }}
        }
    }
}

#[component]
fn InstallmentRow(item: CardInstallmentResponse, on_reversed: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut confirming = use_signal(|| false);
    let mut is_reversing = use_signal(|| false);
    let mut error = use_signal(|| None::<String>);

    // BL-04: digitar o valor errado numa compra não tinha conserto — o
    // backend e o cliente já tinham `reverse_card_purchase`, mas nenhuma
    // tela o chamava. Só faz sentido oferecer o estorno enquanto a
    // parcela ainda está pendente: uma parcela já paga ou cancelada
    // (compra já estornada) não aceita estorno de novo (ver
    // CardService.reverse_purchase, que recusa se qualquer parcela já
    // foi paga).
    let can_reverse = item.status == app_core::types::CardInstallmentStatus::Pending;

    let reverse = {
        let api = api.clone();
        let purchase_id = item.purchase_id;
        move |_| {
            if is_reversing() {
                return;
            }
            let api = api.clone();
            spawn(async move {
                is_reversing.set(true);
                error.set(None);
                match api.client().reverse_card_purchase(purchase_id).await {
                    Ok(_) => {
                        confirming.set(false);
                        on_reversed.call(());
                    }
                    Err(err) => error.set(Some(format!("Não foi possível estornar: {err}"))),
                }
                is_reversing.set(false);
            });
        }
    };

    rsx! {
        li { class: "upcoming-item",
            span { class: "upcoming-name",
                "{item.purchase_description}"
                " · "
                {item.purchase_date.format("%d/%m").to_string()}
                " · Parcela "
                "{item.installment_number}"
            }
            span { class: "upcoming-amount", "R$ {format_brl(item.amount)}" }
            if can_reverse {
                if confirming() {
                    span { class: "hint", "Estornar esta compra? " }
                    button {
                        class: "error",
                        disabled: is_reversing(),
                        onclick: reverse,
                        if is_reversing() { "Estornando..." } else { "Confirmar estorno" }
                    }
                    button { disabled: is_reversing(), onclick: move |_| confirming.set(false), "Voltar" }
                } else {
                    button { onclick: move |_| confirming.set(true), "Estornar" }
                }
            }
        }
        if let Some(message) = error() {
            p { class: "error", role: "alert", "{message}" }
        }
    }
}

#[component]
fn NewPurchaseForm(card: CardResponse, on_created: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let accounts = use_resource(move || {
        let api = api.clone();
        async move { api.client().list_accounts().await }
    });
    let categories = use_resource(move || {
        let api = api.clone();
        async move { api.client().list_categories().await }
    });

    rsx! {
        {match (&*accounts.read(), &*categories.read()) {
            (Some(Ok(account_list)), Some(Ok(category_list))) => rsx! {
                NewPurchaseFormInner {
                    card: card.clone(),
                    accounts: account_list.clone(),
                    categories: category_list.clone(),
                    on_created,
                }
            },
            (Some(Err(err)), _) | (_, Some(Err(err))) => rsx! { p { class: "error", "Erro: {err}" } },
            _ => rsx! { p { "Carregando contas..." } },
        }}
    }
}

#[component]
fn NewPurchaseFormInner(
    card: CardResponse,
    accounts: Vec<AccountResponse>,
    categories: Vec<CategoryResponse>,
    on_created: EventHandler<()>,
) -> Element {
    let api = use_context::<ApiState>();
    let mut description = use_signal(String::new);
    let mut total_amount = use_signal(String::new);
    let mut purchase_date = use_signal(|| Local::now().date_naive());
    let mut installments_count = use_signal(|| "1".to_string());
    let mut expense_account_id = use_signal({
        let accounts = accounts.clone();
        move || accounts.iter().find(|a| a.kind == app_core::types::AccountType::Expense).map(|a| a.id)
    });
    // BL-06: sem categoria, uma compra de cartão nunca contava no
    // orçamento da categoria — "Sem categoria" (None) continua sendo uma
    // opção válida, não um valor que falta preencher.
    let mut category_id = use_signal(|| None::<Uuid>);
    let expense_categories: Vec<CategoryResponse> =
        categories.iter().filter(|c| c.kind == CategoryKind::Expense).cloned().collect();
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    // A18: liga `is_loading` antes do `spawn` — um duplo clique em
    // "Registrar compra" não pode criar duas compras parceladas iguais.
    let submit = move |event: FormEvent| {
        event.prevent_default();
        if is_loading() {
            return;
        }
        let api = api.clone();
        let description_value = description();
        let amount_value = total_amount();
        let purchase_date_value = purchase_date();
        let installments_value = installments_count();
        let category_value = category_id();
        let Some(expense_id) = expense_account_id() else {
            error.set(Some("Cadastre uma conta de despesa primeiro.".to_string()));
            return;
        };
        let card_id = card.id;
        is_loading.set(true);
        spawn(async move {
            error.set(None);
            let Some(amount_decimal) = parse_brl(&amount_value) else {
                error.set(Some("Valores inválidos.".to_string()));
                is_loading.set(false);
                return;
            };
            let Ok(installments_int) = installments_value.parse::<i32>() else {
                error.set(Some("Valores inválidos.".to_string()));
                is_loading.set(false);
                return;
            };
            let result = api
                .client()
                .register_card_purchase(
                    card_id,
                    &CardPurchaseCreateRequest {
                        description: description_value.clone(),
                        purchase_date: purchase_date_value,
                        total_amount: amount_decimal,
                        expense_account_id: expense_id,
                        installments_count: installments_int,
                        currency: "BRL".to_string(),
                        category_id: category_value,
                    },
                )
                .await;
            match result {
                Ok(_) => {
                    description.set(String::new());
                    total_amount.set(String::new());
                    on_created.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    rsx! {
        div { class: "card",
            h3 { "Nova compra" }
            form { onsubmit: submit, class: "form-row",
                label { class: "visually-hidden", r#for: "purchase-description", "Descrição" }
                input {
                    id: "purchase-description",
                    placeholder: "Descrição",
                    value: "{description}",
                    oninput: move |event| description.set(event.value()),
                }
                label { class: "visually-hidden", r#for: "purchase-amount", "Valor total" }
                input {
                    id: "purchase-amount",
                    inputmode: "decimal",
                    placeholder: "Valor total",
                    value: "{total_amount}",
                    oninput: move |event| total_amount.set(event.value()),
                }
                if let Some(parsed) = parse_brl(&total_amount()) {
                    span { class: "field-hint", "= R$ {format_brl(parsed)}" }
                }
                label { class: "visually-hidden", r#for: "purchase-date", "Data da compra" }
                input {
                    id: "purchase-date",
                    r#type: "date",
                    value: "{purchase_date().format(\"%Y-%m-%d\")}",
                    oninput: move |event| {
                        if let Ok(parsed) = chrono::NaiveDate::parse_from_str(&event.value(), "%Y-%m-%d") {
                            purchase_date.set(parsed);
                        }
                    },
                }
                button {
                    r#type: "button",
                    class: "link",
                    onclick: move |_| purchase_date.set(Local::now().date_naive()),
                    "Hoje",
                }
                button {
                    r#type: "button",
                    class: "link",
                    onclick: move |_| purchase_date.set(Local::now().date_naive() - chrono::Duration::days(1)),
                    "Ontem",
                }
                select {
                    "aria-label": "Número de parcelas",
                    onchange: move |event| installments_count.set(event.value()),
                    option { value: "1", "1x" }
                    option { value: "2", "2x" }
                    option { value: "3", "3x" }
                    option { value: "6", "6x" }
                    option { value: "10", "10x" }
                    option { value: "12", "12x" }
                }
                select {
                    "aria-label": "Conta de despesa",
                    onchange: move |event| expense_account_id.set(Uuid::parse_str(&event.value()).ok()),
                    for account in accounts.iter().filter(|a| a.kind == app_core::types::AccountType::Expense) {
                        option { value: "{account.id}", "{account.name}" }
                    }
                }
                select {
                    "aria-label": "Categoria",
                    onchange: move |event| category_id.set(Uuid::parse_str(&event.value()).ok()),
                    option { value: "", "Sem categoria" }
                    for category in expense_categories.iter() {
                        option { value: "{category.id}", "{category.name}" }
                    }
                }
                button { r#type: "submit", disabled: is_loading(), "Registrar compra" }
            }
            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}
