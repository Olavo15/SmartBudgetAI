use dioxus::prelude::*;

use crate::api_state::ApiState;
use crate::components::AuthShell;

/// Versão do texto abaixo que o usuário aceita no cadastro — enviada ao
/// backend em `RegisterRequest.terms_version` e gravada em
/// `User.terms_version`/`terms_accepted_at` (ver backend/app/modules/
/// identity/service.py) como registro de consentimento (B13). O backend
/// recusa qualquer valor diferente do definido em
/// `app.modules.identity.schemas.CURRENT_TERMS_VERSION` — os dois
/// precisam mudar juntos. Incrementar sempre que o texto abaixo mudar de
/// forma relevante; quem já aceitou uma versão anterior precisa aceitar a
/// nova antes de continuar usando o app (ver ReacceptTermsPage).
pub const CURRENT_TERMS_VERSION: &str = "2";

pub const PRIVACY_CONTACT_EMAIL: &str = "olavoregisdev@gmail.com";
pub const DATA_PROTECTION_OFFICER: &str = "Olavo Regis";

#[component]
fn LegalContent() -> Element {
    rsx! {
        h2 { class: "auth-heading", "Termos de Uso" }
        p { class: "auth-subtext",
            "O SmartBudget AI é uma ferramenta de controle financeiro pessoal. Não somos uma "
            "instituição financeira, não custodiamos dinheiro e não executamos pagamentos, "
            "transferências ou cobranças reais em seu nome — todo saldo, conta, cartão, dívida e "
            "transação registrados no aplicativo são lançamentos informados por você, para fins de "
            "organização e acompanhamento pessoal."
        }
        p { class: "auth-subtext",
            "Ao criar uma conta, você concorda em: fornecer informações verdadeiras; manter sua "
            "senha e seu segundo fator de autenticação em sigilo, sendo responsável por qualquer "
            "atividade realizada com suas credenciais; e usar o aplicativo apenas para gestão "
            "financeira pessoal, não para fins comerciais ou em nome de terceiros."
        }
        p { class: "auth-subtext",
            "O assistente SmartAI responde com base nos dados que você mesmo cadastrou e em "
            "estimativas automáticas (previsões, hábitos de consumo). Essas respostas são "
            "informativas, não constituem aconselhamento financeiro, contábil ou de investimento, e "
            "podem conter imprecisões — a decisão final sobre qualquer gasto, dívida ou investimento "
            "é sempre sua."
        }
        p { class: "auth-subtext",
            "Você pode encerrar o uso do aplicativo quando quiser, excluindo sua conta pela tela de "
            "Segurança. Nos reservamos o direito de suspender contas usadas de forma abusiva (ex.: "
            "tentativa de acesso indevido a outras contas, sobrecarga deliberada do serviço)."
        }

        h2 { class: "auth-heading", "Política de Privacidade" }
        p { class: "auth-subtext",
            "Guardamos os dados financeiros que você cadastra (contas, transações, cartões, "
            "dívidas, orçamentos, metas) e o histórico de conversas com o SmartAI, pelo tempo em "
            "que sua conta existir, para oferecer o serviço de controle financeiro e as análises do "
            "assistente. Seus dados são isolados por usuário no banco de dados (controle de acesso "
            "por linha, aplicado pelo próprio banco, não só pelo código) e protegidos por "
            "autenticação com senha com Argon2id e, opcionalmente, verificação em duas etapas."
        }
        p { class: "auth-subtext",
            "Não compartilhamos, vendemos nem cedemos seus dados pessoais ou financeiros a "
            "terceiros para fins de publicidade. O processamento do assistente de IA roda localmente "
            "(não enviamos suas perguntas a um provedor de IA externo); indicadores econômicos "
            "públicos (ex.: Selic, IPCA) usados pelo app vêm de fontes abertas e não identificam você."
        }
        p { class: "auth-subtext",
            "De acordo com a Lei Geral de Proteção de Dados (LGPD), você tem direito a confirmar a "
            "existência de tratamento, acessar, corrigir, exportar e excluir seus dados pessoais, além "
            "de revogar o consentimento dado. Na prática: a tela de Segurança permite exportar uma "
            "cópia completa dos seus dados em formato estruturado e excluir sua conta definitivamente "
            "a qualquer momento (exige confirmar sua senha atual e, se ativado, o código de "
            "verificação em duas etapas) — a exclusão remove todos os seus registros do banco de "
            "dados principal; cópias de segurança já realizadas antes da exclusão são descartadas "
            "conforme o ciclo normal de rotação de backups do serviço, não instantaneamente."
        }
        p { class: "auth-subtext",
            "Encarregado pelo tratamento de dados pessoais (Art. 41 da LGPD): "
            strong { "{DATA_PROTECTION_OFFICER}" }
            ". Para exercer qualquer um dos direitos acima, tirar dúvidas sobre seus dados ou "
            "reportar uma suspeita de incidente de segurança, entre em contato pelo e-mail: "
            strong { "{PRIVACY_CONTACT_EMAIL}" }
            "."
        }
        p { class: "auth-subtext",
            "Podemos atualizar estes Termos e esta Política periodicamente. Quando uma mudança for "
            "relevante, pediremos que você revise e aceite a nova versão antes de continuar usando o "
            "aplicativo; a versão vigente e a data do seu aceite ficam registradas na sua conta."
        }
    }
}

#[component]
pub fn LegalPage(on_back: EventHandler<()>) -> Element {
    rsx! {
        AuthShell {
            div { class: "legal-page",
                LegalContent {}
                button { class: "btn-primary", onclick: move |_| on_back.call(()), "Voltar" }
            }
        }
    }
}

/// BL-07: tela de bloqueio para quem aceitou uma versão anterior dos
/// Termos (ver ApiState::needs_terms_reaccept) — a pessoa não acessa o
/// resto do app até aceitar a versão vigente ou sair.
#[component]
pub fn ReacceptTermsPage(on_accepted: EventHandler<()>) -> Element {
    let api = use_context::<ApiState>();
    let mut error = use_signal(|| None::<String>);
    let mut is_saving = use_signal(|| false);

    let accept = move |_| {
        if is_saving() {
            return;
        }
        let api = api.clone();
        is_saving.set(true);
        spawn(async move {
            error.set(None);
            match api.accept_terms().await {
                Ok(()) => on_accepted.call(()),
                Err(err) => error.set(Some(err.to_string())),
            }
            is_saving.set(false);
        });
    };

    rsx! {
        AuthShell {
            div { class: "legal-page",
                p { class: "legal-disclaimer",
                    "Atualizamos os Termos de Uso e a Política de Privacidade. Revise abaixo e aceite "
                    "para continuar usando o SmartBudget AI."
                }
                LegalContent {}
                if let Some(message) = error() {
                    p { class: "error", role: "alert", "{message}" }
                }
                button {
                    class: "btn-primary",
                    disabled: is_saving(),
                    onclick: accept,
                    if is_saving() { "Salvando..." } else { "Li e aceito os novos Termos" }
                }
                button {
                    class: "switch-link",
                    disabled: is_saving(),
                    onclick: move |_| api.logout(),
                    "Sair",
                }
            }
        }
    }
}
