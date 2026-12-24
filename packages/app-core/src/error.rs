use serde::Deserialize;
use std::fmt;

#[derive(Debug, Deserialize)]
struct ErrorBody {
    error: ErrorDetail,
}

#[derive(Debug, Deserialize)]
struct ErrorDetail {
    code: String,
    message: String,
}

#[derive(Debug, Clone, PartialEq)]
pub enum ApiError {
    /// Erro estruturado devolvido pela API (ver app/core/errors.py no backend).
    Api { code: String, message: String },
    /// Resposta sem o corpo de erro estruturado esperado.
    Unexpected { status: u16, body: String },
    /// Falha de rede/transporte antes de obter uma resposta HTTP.
    Network(String),
}

impl fmt::Display for ApiError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            ApiError::Api { message, .. } => write!(f, "{message}"),
            // A6: `body` nunca é exibido — numa resposta de erro que não
            // bate com o formato estruturado esperado (ex.: um 500 cru de
            // um proxy, ou — antes desta correção — o 422 padrão do
            // FastAPI, que inclui `input`, o valor bruto submetido, campo a
            // campo; para um campo de senha isso mostrava a senha em texto
            // puro na tela), ele pode conter qualquer coisa que o servidor
            // tenha devolvido.
            ApiError::Unexpected { status, .. } => {
                write!(f, "Erro inesperado do servidor (código {status}). Tente novamente em instantes.")
            }
            // Mesma lógica: o texto de erro do `reqwest` é detalhe de
            // transporte (endereço, porta, motivo de baixo nível), não uma
            // mensagem pensada para o usuário final.
            ApiError::Network(_) => write!(f, "Falha de conexão. Verifique sua internet e tente novamente."),
        }
    }
}

impl ApiError {
    pub(crate) fn from_body(status: u16, body: &str) -> Self {
        match serde_json::from_str::<ErrorBody>(body) {
            Ok(parsed) => ApiError::Api {
                code: parsed.error.code,
                message: parsed.error.message,
            },
            Err(_) => ApiError::Unexpected {
                status,
                body: body.to_string(),
            },
        }
    }

    /// A7: único sinal que deve disparar o logout automático do cliente
    /// (ver ApiClient::handle_unauthorized) — "session_expired" é o código
    /// que `IdentityService.get_current_user` usa especificamente quando o
    /// bearer token em si é inválido/expirado/revogado (ver
    /// backend/app/core/errors.py). Qualquer outro erro (ex.: código de
    /// MFA errado, senha atual incorreta) usa um código diferente e nunca
    /// deve derrubar a sessão local.
    pub(crate) fn is_session_expired(&self) -> bool {
        matches!(self, ApiError::Api { code, .. } if code == "session_expired")
    }
}

impl From<reqwest::Error> for ApiError {
    fn from(err: reqwest::Error) -> Self {
        ApiError::Network(err.to_string())
    }
}
