use dioxus::prelude::*;

use crate::components::AuthShell;

/// Versão do texto abaixo que o usuário aceita no cadastro — enviada ao
/// backend em `RegisterRequest.terms_version` e gravada em
/// `User.terms_version`/`terms_accepted_at` (ver backend/app/modules/
/// identity/service.py) como registro de consentimento (B13). Incrementar
/// este valor sempre que o texto abaixo mudar de forma relevante.
pub const CURRENT_TERMS_VERSION: &str = "1";

/// Termos de Uso e Política de Privacidade.
///
/// TEXTO PLACEHOLDER — isto é uma minuta técnica para destravar o fluxo de
/// cadastro (que hoje linkava para uma página inexistente), não é um texto
/// jurídico revisado. Antes de qualquer uso real com dados de usuários de
/// verdade, este conteúdo precisa ser escrito/validado por um advogado,
/// especialmente quanto à LGPD (ver docs/LGPD.md) e aos dados financeiros
/// sensíveis que o produto processa.
#[component]
pub fn LegalPage(on_back: EventHandler<()>) -> Element {
    rsx! {
        AuthShell {
            div { class: "legal-page",
                p { class: "legal-disclaimer",
                    "⚠ Minuta para fins de desenvolvimento — este texto ainda não foi revisado por um advogado e não deve ser considerado juridicamente válido."
                }

                h2 { class: "auth-heading", "Termos de Uso" }
                p { class: "auth-subtext",
                    "Ao usar o SmartBudget AI, você concorda em fornecer informações financeiras verdadeiras, "
                    "manter suas credenciais em sigilo e usar o aplicativo apenas para gestão pessoal das suas finanças. "
                    "O SmartBudget AI não é uma instituição financeira, não custodia dinheiro e não executa pagamentos "
                    "reais em seu nome — todos os registros são lançamentos informados por você."
                }

                h2 { class: "auth-heading", "Política de Privacidade" }
                p { class: "auth-subtext",
                    "Guardamos os dados que você cadastra (contas, transações, cartões, metas) para oferecer o "
                    "serviço de controle financeiro e as análises do assistente de IA. Seus dados são isolados por "
                    "usuário no banco de dados (controle de acesso por linha) e nunca são compartilhados com "
                    "terceiros para fins de publicidade."
                }
                p { class: "auth-subtext",
                    "Você pode exportar uma cópia de todos os seus dados ou excluir definitivamente sua conta a "
                    "qualquer momento, diretamente pela tela de Segurança do aplicativo (exige confirmar sua senha "
                    "atual, e o código de autenticação de duas etapas se ele estiver ativado) — a exclusão é "
                    "permanente e remove todos os seus registros do banco de dados."
                }
                p { class: "auth-subtext",
                    "Para dúvidas sobre seus dados pessoais ou para reportar uma suspeita de incidente de "
                    "segurança, entre em contato: "
                    strong { "privacidade@smartbudget.ai" }
                    "."
                }

                button { class: "btn-primary", onclick: move |_| on_back.call(()), "Voltar" }
            }
        }
    }
}
