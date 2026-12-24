use dioxus::prelude::*;

use crate::components::icons::LogoMark;

#[component]
pub fn AuthShell(children: Element) -> Element {
    rsx! {
        div { class: "auth-page",
            div { class: "auth-card",
                div { class: "auth-logo",
                    LogoMark {}
                    h1 {
                        "SmartBudget "
                        span { class: "accent", "AI" }
                    }
                    p { class: "auth-tagline", "Sua inteligência financeira pessoal" }
                }
                {children}
            }
        }
    }
}
