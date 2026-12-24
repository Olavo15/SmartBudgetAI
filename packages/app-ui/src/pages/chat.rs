use app_core::types::{MemoryFactCreateRequest, MemoryFactResponse, MessageCreateRequest, MessageResponse, MessageRole};
use dioxus::prelude::*;
use uuid::Uuid;

use crate::api_state::ApiState;

#[component]
pub fn ChatPage() -> Element {
    let api = use_context::<ApiState>();
    let conversation = use_resource(move || {
        let api = api.clone();
        async move { api.client().get_current_conversation().await }
    });

    rsx! {
        div { class: "page chat-page",
            h2 { "SmartAI" }
            p { class: "hint", "Modelo local · dados só via ferramentas · não movimenta dinheiro" }
            {match &*conversation.read() {
                None => rsx! { p { "Carregando..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(conv)) => rsx! { ChatConversation { conversation_id: conv.id } },
            }}

            h3 { "O que o SmartAI lembra de você" }
            p { class: "hint", "Fatos e preferências que você registrou. Você pode apagar a qualquer momento." }
            MemorySection {}
        }
    }
}

#[component]
fn MemorySection() -> Element {
    let api = use_context::<ApiState>();
    let mut refresh = use_signal(|| 0u32);

    let facts = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().list_memory_facts().await }
    });

    rsx! {
        {match &*facts.read() {
            None => rsx! { p { "Carregando..." } },
            Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
            Some(Ok(list)) if list.is_empty() => rsx! { p { "Nenhum fato guardado ainda." } },
            Some(Ok(list)) => rsx! {
                div { class: "budget-categories",
                    for fact in list.iter() {
                        MemoryFactRow { fact: fact.clone(), on_deleted: move |_| refresh.set(refresh() + 1) }
                    }
                }
            },
        }}
        MemoryFactForm { on_created: move |_| refresh.set(refresh() + 1) }
    }
}

#[component]
fn MemoryFactRow(fact: MemoryFactResponse, on_deleted: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let fact_id = fact.id;
    let mut error = use_signal(|| None::<String>);
    let delete = move |_| {
        let api = api.clone();
        spawn(async move {
            error.set(None);
            match api.client().forget_fact(fact_id).await {
                Ok(_) => on_deleted.call(()),
                Err(err) => error.set(Some(err.to_string())),
            }
        });
    };

    rsx! {
        div { class: "budget-category-row",
            div { class: "budget-category-label",
                span { "{fact.kind}: {fact.key}" }
                span { "{fact.value}" }
            }
            button { r#type: "button", class: "link-button", onclick: delete, "Apagar" }
            if let Some(message) = error() {
                p { class: "error", role: "alert", "{message}" }
            }
        }
    }
}

#[component]
fn MemoryFactForm(on_created: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut kind = use_signal(String::new);
    let mut key = use_signal(String::new);
    let mut value = use_signal(String::new);
    let mut error = use_signal(|| None::<String>);
    let mut is_loading = use_signal(|| false);

    let submit = move |event: FormEvent| {
        event.prevent_default();
        let api = api.clone();
        let kind_value = kind();
        let key_value = key();
        let value_value = value();
        spawn(async move {
            is_loading.set(true);
            error.set(None);
            let result = api
                .client()
                .remember_fact(&MemoryFactCreateRequest { kind: kind_value, key: key_value, value: value_value })
                .await;
            match result {
                Ok(_) => {
                    kind.set(String::new());
                    key.set(String::new());
                    value.set(String::new());
                    on_created.call(());
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_loading.set(false);
        });
    };

    rsx! {
        form { onsubmit: submit, class: "form-row",
            label { class: "visually-hidden", r#for: "memory-kind", "Tipo" }
            input {
                id: "memory-kind",
                placeholder: "Tipo (ex: preferência)",
                value: "{kind}",
                oninput: move |event| kind.set(event.value()),
            }
            label { class: "visually-hidden", r#for: "memory-key", "Chave" }
            input {
                id: "memory-key",
                placeholder: "Chave (ex: limite_alerta)",
                value: "{key}",
                oninput: move |event| key.set(event.value()),
            }
            label { class: "visually-hidden", r#for: "memory-value", "Valor" }
            input {
                id: "memory-value",
                placeholder: "Valor",
                value: "{value}",
                oninput: move |event| value.set(event.value()),
            }
            button { r#type: "submit", disabled: is_loading(),
                if is_loading() { "Salvando..." } else { "+ Lembrar" },
            }
        }
        if let Some(message) = error() {
            p { class: "error", role: "alert", "{message}" }
        }
    }
}

#[component]
fn ChatConversation(conversation_id: Uuid) -> Element {
    let api = use_context::<ApiState>();
    let mut refresh = use_signal(|| 0u32);
    let mut draft = use_signal(String::new);
    let mut is_sending = use_signal(|| false);
    let mut error = use_signal(|| None::<String>);

    let messages = use_resource(move || {
        let api = api.clone();
        let _ = refresh();
        async move { api.client().list_messages(conversation_id).await }
    });

    let send = move |event: FormEvent| {
        event.prevent_default();
        let api = api.clone();
        let content = draft();
        if content.trim().is_empty() {
            return;
        }
        spawn(async move {
            is_sending.set(true);
            error.set(None);
            let result = api
                .client()
                .send_chat_message(conversation_id, &MessageCreateRequest { content })
                .await;
            match result {
                Ok(_) => {
                    draft.set(String::new());
                    refresh.set(refresh() + 1);
                }
                Err(err) => error.set(Some(err.to_string())),
            }
            is_sending.set(false);
        });
    };

    rsx! {
        div { class: "chat-box",
            {match &*messages.read() {
                None => rsx! { p { "Carregando mensagens..." } },
                Some(Err(err)) => rsx! { p { class: "error", "Erro: {err}" } },
                Some(Ok(list)) => rsx! { ChatMessages { messages: list.clone() } },
            }}
        }
        if is_sending() {
            p { class: "hint", "O SmartAI está pensando..." }
        }
        if let Some(message) = error() {
            p { class: "error", role: "alert", "{message}" }
        }
        form { onsubmit: send, class: "chat-input-row",
            label { class: "visually-hidden", r#for: "chat-draft", "Pergunte sobre suas finanças" }
            input {
                id: "chat-draft",
                placeholder: "Pergunte sobre suas finanças",
                value: "{draft}",
                oninput: move |event| draft.set(event.value()),
            }
            button { r#type: "submit", disabled: is_sending(), "Enviar" }
        }
    }
}

#[component]
fn ChatMessages(messages: Vec<MessageResponse>) -> Element {
    if messages.is_empty() {
        return rsx! { p { "Pergunte algo pro SmartAI sobre suas finanças." } };
    }
    rsx! {
        div { class: "chat-messages",
            for message in messages.iter() {
                ChatBubble { message: message.clone() }
            }
        }
    }
}

#[component]
fn ChatBubble(message: MessageResponse) -> Element {
    let tool_names = message
        .tool_calls
        .iter()
        .map(|t| t.name.replace('_', " "))
        .collect::<Vec<_>>()
        .join(", ");

    rsx! {
        div {
            class: match message.role {
                MessageRole::User => "chat-bubble user",
                _ => "chat-bubble assistant",
            },
            p { "{message.content}" }
            if !message.tool_calls.is_empty() {
                p { class: "chat-tools-used", "Consultou: {tool_names}" }
            }
        }
    }
}
