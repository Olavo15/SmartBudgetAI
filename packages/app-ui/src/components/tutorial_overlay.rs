use dioxus::prelude::*;

use crate::api_state::ApiState;
use crate::components::icons::IconArrowRight;

const ROBOT_MASCOT: Asset = asset!("/assets/robot-mascot.png");

struct TutorialStep {
    title: &'static str,
    body: &'static str,
}

const STEPS: &[TutorialStep] = &[
    TutorialStep {
        title: "Olá! Eu sou o SmartAI 👋",
        body: "Vou te mostrar rapidinho como o SmartBudget AI funciona. São só alguns passos — você pode pular quando quiser.",
    },
    TutorialStep {
        title: "Contas",
        body: "Cadastre suas contas (corrente, poupança, carteira) para o sistema acompanhar seus saldos automaticamente a cada movimentação.",
    },
    TutorialStep {
        title: "Transações",
        body: "Registre receitas, despesas e transferências. A IA sugere a categoria de cada gasto com base no que você já lançou antes.",
    },
    TutorialStep {
        title: "Cartões e dívidas",
        body: "Acompanhe faturas de cartão, parcelas e dívidas em \"Vencimentos e dívidas\" — tudo entra automaticamente no seu fluxo de caixa.",
    },
    TutorialStep {
        title: "Planejamento",
        body: "Defina orçamentos por categoria e metas de economia. Eu aviso quando um orçamento está perto de estourar.",
    },
    TutorialStep {
        title: "SmartAI",
        body: "Converse comigo na aba \"SmartAI\" — posso consultar seus saldos, dívidas e orçamento em tempo real para responder suas perguntas.",
    },
    TutorialStep {
        title: "Alertas",
        body: "Em \"Alertas\" você recebe avisos de vencimento, atraso e saldo baixo — e pode ajustar quando e quantos alertas quer receber.",
    },
    TutorialStep {
        title: "Segurança",
        body: "Em \"Segurança\" você pode ativar a autenticação em duas etapas (MFA) para proteger ainda mais sua conta.",
    },
    TutorialStep {
        title: "Pronto para começar!",
        body: "É isso! Você pode reabrir este tutorial a qualquer momento clicando em \"Como funciona\" no menu lateral.",
    },
];

#[component]
pub fn TutorialOverlay(on_close: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut step = use_signal(|| 0usize);
    let last_step = STEPS.len() - 1;

    let finish = move || {
        let api = api.clone();
        spawn(async move {
            let _ = api.complete_tutorial().await;
            on_close.call(());
        });
    };

    let current = &STEPS[step()];

    rsx! {
        div {
            class: "tutorial-overlay",
            // U7: dialog modal de verdade para leitor de tela (antes não
            // havia `role`/`aria-modal` nenhum) e Esc fecha o tutorial, como
            // em qualquer modal — antes só dava para fechar clicando
            // exatamente no "Pular"/"Vamos lá!".
            role: "dialog",
            "aria-modal": "true",
            "aria-label": "Tutorial do SmartBudget AI",
            tabindex: "-1",
            onmounted: move |event| { let _ = event.set_focus(true); },
            onkeydown: move |event| {
                if event.key() == Key::Escape {
                    finish();
                }
            },
            div { class: "tutorial-card",
                button { class: "tutorial-skip", r#type: "button", onclick: move |_| finish(), "Pular" }

                img { class: "tutorial-mascot", src: ROBOT_MASCOT, alt: "Mascote SmartBudget AI" }

                h2 { class: "tutorial-title", "{current.title}" }
                p { class: "tutorial-body", "{current.body}" }

                div { class: "tutorial-dots",
                    for (index , _) in STEPS.iter().enumerate() {
                        span {
                            key: "{index}",
                            class: if index == step() { "tutorial-dot active" } else { "tutorial-dot" },
                        }
                    }
                }

                div { class: "tutorial-nav",
                    if step() > 0 {
                        button {
                            class: "tutorial-back",
                            r#type: "button",
                            onclick: move |_| step.set(step().saturating_sub(1)),
                            "Voltar"
                        }
                    }
                    if step() < last_step {
                        button {
                            class: "btn-primary",
                            r#type: "button",
                            onclick: move |_| step.set(step() + 1),
                            "Próximo"
                            IconArrowRight {}
                        }
                    } else {
                        button { class: "btn-primary", r#type: "button", onclick: move |_| finish(), "Vamos lá!" }
                    }
                }
            }
        }
    }
}
