use dioxus::prelude::*;

use crate::components::icons::LogoMark;
use crate::view::View;

/// B16/U1: abaixo de 768px (ver `@media` em assets/main.css) a sidebar de
/// 240px fixos some e dá lugar a esta barra — os 10 itens não cabem todos
/// nela, então só os 4 mais usados ficam fixos e o resto entra em "Mais".
const BOTTOM_NAV_PRIMARY: [(&str, View); 4] =
    [("Início", View::Dashboard), ("Transações", View::Transactions), ("Contas", View::Accounts), ("Cartões", View::Cards)];

#[component]
pub fn AppShell(
    active: View,
    on_navigate: EventHandler<View>,
    on_open_tutorial: EventHandler<()>,
    on_logout: EventHandler<()>,
    children: Element,
) -> Element {
    let mut show_more = use_signal(|| false);
    let is_primary_active = BOTTOM_NAV_PRIMARY.iter().any(|(_, view)| *view == active);

    rsx! {
        div { class: "shell",
            aside { class: "sidebar",
                div { class: "sidebar-logo",
                    LogoMark {}
                    h1 {
                        "SmartBudget "
                        span { class: "accent", "AI" }
                    }
                }
                nav { class: "sidebar-nav",
                    SidebarLink {
                        label: "Dashboard",
                        is_active: active == View::Dashboard,
                        onclick: move |_| on_navigate.call(View::Dashboard),
                    }
                    SidebarLink {
                        label: "Transações",
                        is_active: active == View::Transactions,
                        onclick: move |_| on_navigate.call(View::Transactions),
                    }
                    SidebarLink {
                        label: "Contas",
                        is_active: active == View::Accounts,
                        onclick: move |_| on_navigate.call(View::Accounts),
                    }
                    SidebarLink {
                        label: "Cartões",
                        is_active: active == View::Cards,
                        onclick: move |_| on_navigate.call(View::Cards),
                    }
                    SidebarLink {
                        label: "Vencimentos e dívidas",
                        is_active: active == View::Upcoming,
                        onclick: move |_| on_navigate.call(View::Upcoming),
                    }
                    SidebarLink {
                        label: "Planejamento",
                        is_active: active == View::Planning,
                        onclick: move |_| on_navigate.call(View::Planning),
                    }
                    SidebarLink {
                        label: "Relatórios",
                        is_active: active == View::Reports,
                        onclick: move |_| on_navigate.call(View::Reports),
                    }
                    SidebarLink {
                        label: "SmartAI",
                        is_active: active == View::Chat,
                        onclick: move |_| on_navigate.call(View::Chat),
                    }
                    SidebarLink {
                        label: "Alertas",
                        is_active: active == View::Notifications,
                        onclick: move |_| on_navigate.call(View::Notifications),
                    }
                    SidebarLink {
                        label: "Segurança",
                        is_active: active == View::Security,
                        onclick: move |_| on_navigate.call(View::Security),
                    }
                }
                div { class: "sidebar-spacer" }
                button {
                    class: "sidebar-link",
                    onclick: move |_| on_open_tutorial.call(()),
                    "Como funciona"
                }
                div { class: "sidebar-footer",
                    strong { "Núcleo independente" }
                    p { "Saldos e alertas funcionam mesmo sem a IA." }
                }
                button { class: "sidebar-logout", onclick: move |_| on_logout.call(()), "Sair" }
            }
            main { class: "main-content", {children} }
            nav { class: "bottom-nav",
                for (label , view) in BOTTOM_NAV_PRIMARY {
                    BottomNavLink {
                        label,
                        is_active: active == view,
                        onclick: move |_| {
                            show_more.set(false);
                            on_navigate.call(view);
                        },
                    }
                }
                BottomNavLink {
                    label: "Mais",
                    is_active: show_more() || (!is_primary_active && active != View::Login),
                    onclick: move |_| show_more.set(!show_more()),
                }
            }
            if show_more() {
                div { class: "bottom-nav-more",
                    button {
                        class: "bottom-nav-more-backdrop",
                        "aria-label": "Fechar menu",
                        onclick: move |_| show_more.set(false),
                    }
                    div { class: "bottom-nav-more-sheet",
                        MoreNavLink {
                            label: "Vencimentos e dívidas",
                            is_active: active == View::Upcoming,
                            onclick: move |_| {
                                show_more.set(false);
                                on_navigate.call(View::Upcoming);
                            },
                        }
                        MoreNavLink {
                            label: "Planejamento",
                            is_active: active == View::Planning,
                            onclick: move |_| {
                                show_more.set(false);
                                on_navigate.call(View::Planning);
                            },
                        }
                        MoreNavLink {
                            label: "Relatórios",
                            is_active: active == View::Reports,
                            onclick: move |_| {
                                show_more.set(false);
                                on_navigate.call(View::Reports);
                            },
                        }
                        MoreNavLink {
                            label: "SmartAI",
                            is_active: active == View::Chat,
                            onclick: move |_| {
                                show_more.set(false);
                                on_navigate.call(View::Chat);
                            },
                        }
                        MoreNavLink {
                            label: "Alertas",
                            is_active: active == View::Notifications,
                            onclick: move |_| {
                                show_more.set(false);
                                on_navigate.call(View::Notifications);
                            },
                        }
                        MoreNavLink {
                            label: "Segurança",
                            is_active: active == View::Security,
                            onclick: move |_| {
                                show_more.set(false);
                                on_navigate.call(View::Security);
                            },
                        }
                        MoreNavLink {
                            label: "Como funciona",
                            is_active: false,
                            onclick: move |_| {
                                show_more.set(false);
                                on_open_tutorial.call(());
                            },
                        }
                        MoreNavLink {
                            label: "Sair",
                            is_active: false,
                            onclick: move |_| on_logout.call(()),
                        }
                    }
                }
            }
        }
    }
}

#[component]
fn BottomNavLink(label: &'static str, is_active: bool, onclick: EventHandler<()>) -> Element {
    rsx! {
        button {
            class: if is_active { "bottom-nav-link active" } else { "bottom-nav-link" },
            onclick: move |_| onclick.call(()),
            "{label}"
        }
    }
}

#[component]
fn MoreNavLink(label: &'static str, is_active: bool, onclick: EventHandler<()>) -> Element {
    rsx! {
        button {
            class: if is_active { "bottom-nav-more-link active" } else { "bottom-nav-more-link" },
            onclick: move |_| onclick.call(()),
            "{label}"
        }
    }
}

#[component]
fn SidebarLink(label: String, is_active: bool, onclick: EventHandler<()>) -> Element {
    rsx! {
        button {
            class: if is_active { "sidebar-link active" } else { "sidebar-link" },
            onclick: move |_| onclick.call(()),
            "{label}"
        }
    }
}
