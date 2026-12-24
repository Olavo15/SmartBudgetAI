use app_core::types::{
    AccountUpdateRequest, CardUpdateRequest, MfaEnrollStartResponse, PasswordResetConfirmRequest,
    PasswordResetStartRequest, PasswordResetStartResponse, TransactionUpdateRequest, UserResponse,
};
use app_core::{token_store, ApiClient, ApiError};
use dioxus::prelude::*;
use uuid::Uuid;

/// Resultado da etapa 1 do login (ver `api_core::types::LoginResponse`).
#[derive(Clone, Debug, PartialEq)]
pub enum LoginOutcome {
    LoggedIn,
    MfaRequired { challenge_token: String },
}

/// U15: distingue "sem sessão salva" (mostra login, normal) de "a API não
/// respondeu" (mostra aviso de conexão, não o login) — as duas antes
/// resultavam no mesmo `false` de `restore_session`, e a tela de login sem
/// nenhum aviso parecia um logout silencioso para quem tinha uma sessão de
/// 30 dias ainda válida, só por causa de uma queda de rede passageira.
#[derive(Clone, Debug, PartialEq)]
pub enum SessionRestoreOutcome {
    Restored,
    NoSavedSession,
    NetworkError,
}

#[derive(Clone, Copy)]
pub struct ApiState {
    client: Signal<ApiClient>,
    pub current_user: Signal<Option<UserResponse>>,
}

impl ApiState {
    pub fn new(base_url: &str) -> Self {
        Self::from_client(ApiClient::new(base_url))
    }

    pub fn new_with_trusted_ca(base_url: &str, ca_pem: &[u8]) -> Result<Self, ApiError> {
        Ok(Self::from_client(ApiClient::new_with_trusted_ca(base_url, ca_pem)?))
    }

    fn from_client(client: ApiClient) -> Self {
        let current_user = Signal::new(None);
        // Qualquer 401 (sessão expirada/revogada em qualquer chamada, de
        // qualquer página) desloga o usuário automaticamente em vez de
        // deixá-lo preso numa tela de erro genérica sem saída.
        let mut user_on_unauthorized = current_user;
        client.set_on_unauthorized(move || {
            token_store::clear_token();
            user_on_unauthorized.set(None);
        });
        Self { client: Signal::new(client), current_user }
    }

    pub fn client(&self) -> ApiClient {
        self.client.read().clone()
    }

    pub fn is_authenticated(&self) -> bool {
        self.current_user.read().is_some()
    }

    /// Tenta restaurar a sessão a partir do token persistido (ver
    /// `app_core::token_store`) — chamado uma vez na inicialização do app,
    /// para um F5 (web) ou reinício do processo (desktop/mobile) não
    /// derrubar silenciosamente uma sessão que o servidor ainda considera
    /// válida. Se o token persistido não for mais válido, ele é descartado.
    pub async fn restore_session(mut self) -> SessionRestoreOutcome {
        let Some(token) = token_store::load_token() else {
            return SessionRestoreOutcome::NoSavedSession;
        };
        self.client().set_token(Some(token));
        match self.client().me().await {
            Ok(user) => {
                self.current_user.set(Some(user));
                SessionRestoreOutcome::Restored
            }
            // Só descarta o token persistido quando o backend disse
            // explicitamente que a sessão é inválida (401). Falha de
            // rede/timeout (ex.: backend fora do ar no boot, o mesmo
            // timeout de 15s que existe para não travar a tela) NÃO deve
            // apagar uma sessão de 30 dias ainda válida — sem essa
            // distinção, um único blip de rede no boot convertia "lembrar
            // de mim" em logout silencioso e aleatório.
            Err(ApiError::Api { ref code, .. }) if code == "unauthorized" => {
                self.client().set_token(None);
                token_store::clear_token();
                SessionRestoreOutcome::NoSavedSession
            }
            Err(ApiError::Network(_)) => SessionRestoreOutcome::NetworkError,
            Err(_) => SessionRestoreOutcome::NoSavedSession,
        }
    }

    pub async fn login(mut self, email: &str, password: &str, remember_me: bool) -> Result<LoginOutcome, ApiError> {
        let result = self.client().login(email, password).await?;
        if result.mfa_required {
            let challenge_token = result.challenge_token.unwrap_or_default();
            return Ok(LoginOutcome::MfaRequired { challenge_token });
        }

        self.set_session(result.access_token, Some(result.user), remember_me);
        Ok(LoginOutcome::LoggedIn)
    }

    pub async fn verify_mfa(mut self, challenge_token: &str, code: &str, remember_me: bool) -> Result<(), ApiError> {
        let session = self.client().verify_mfa(challenge_token, code).await?;
        self.set_session(Some(session.access_token), Some(session.user), remember_me);
        Ok(())
    }

    fn set_session(&mut self, token: Option<String>, user: Option<UserResponse>, remember_me: bool) {
        if let Some(token) = &token {
            if remember_me {
                token_store::save_token(token);
            } else {
                // A8: sem isto, logar sem "Lembrar de mim" não apagava um
                // token salvo numa sessão anterior (ex.: outra pessoa no
                // mesmo computador marcou "lembrar" antes) — o próximo
                // reinício do app restaurava a conta errada.
                token_store::clear_token();
            }
        }
        self.client().set_token(token);
        self.current_user.set(user);
    }

    pub async fn register_and_login(
        self,
        email: &str,
        password: &str,
        name: &str,
        terms_version: &str,
    ) -> Result<LoginOutcome, ApiError> {
        self.client().register(email, password, name, terms_version).await?;
        // Quem acabou de criar a conta já demonstrou intenção de uso
        // contínuo — manter a sessão entre reinícios por padrão aqui evita
        // forçar um segundo login imediatamente após o cadastro.
        self.login(email, password, true).await
    }

    /// A8: antes, "Sair" só limpava o estado local — nenhuma chamada ia
    /// para a API, e o token continuava válido no servidor por até 30
    /// dias (ele fica em `localStorage`, legível por qualquer XSS). Limpa
    /// o estado local IMEDIATAMENTE (a UI não deve travar esperando a
    /// rede) e dispara a revogação do lado do servidor em segundo plano,
    /// usando o token capturado ANTES de limpar (ver
    /// ApiClient::revoke_session) — se lesse o token depois, já teria sido
    /// apagado e a chamada sairia sem Authorization.
    pub fn logout(mut self) {
        let client = self.client();
        let token = client.token();
        self.client().set_token(None);
        token_store::clear_token();
        self.current_user.set(None);
        if let Some(token) = token {
            spawn(async move {
                let _ = client.revoke_session(&token).await;
            });
        }
    }

    /// A8: "Sair de todos os dispositivos" — revoga toda sessão ativa do
    /// usuário no servidor (não só a atual) antes de limpar o estado local.
    pub async fn logout_all_devices(mut self) -> Result<(), ApiError> {
        self.client().logout_all_devices().await?;
        self.client().set_token(None);
        token_store::clear_token();
        self.current_user.set(None);
        Ok(())
    }

    pub async fn export_my_data(self) -> Result<serde_json::Value, ApiError> {
        self.client().export_my_data().await
    }

    pub async fn delete_my_account(mut self, password: &str, code: Option<String>) -> Result<(), ApiError> {
        self.client()
            .delete_my_account(&app_core::types::AccountDeletionRequest { password: password.to_string(), code })
            .await?;
        self.client().set_token(None);
        token_store::clear_token();
        self.current_user.set(None);
        Ok(())
    }

    pub async fn start_password_reset(self, email: &str) -> Result<PasswordResetStartResponse, ApiError> {
        self.client()
            .start_password_reset(&PasswordResetStartRequest { email: email.to_string() })
            .await
    }

    pub async fn confirm_password_reset(self, token: &str, new_password: &str) -> Result<(), ApiError> {
        self.client()
            .confirm_password_reset(&PasswordResetConfirmRequest {
                token: token.to_string(),
                new_password: new_password.to_string(),
            })
            .await?;
        Ok(())
    }

    pub async fn start_mfa_enrollment(self, password: &str) -> Result<MfaEnrollStartResponse, ApiError> {
        self.client().start_mfa_enrollment(password).await
    }

    /// Devolve os códigos de recuperação (A9) — a resposta só os traz em
    /// texto puro UMA vez; o chamador (`ConfirmMfaForm`) precisa exibi-los
    /// ao usuário antes de prosseguir, já que não há outra forma de
    /// recuperá-los depois.
    pub async fn confirm_mfa_enrollment(mut self, code: &str) -> Result<Vec<String>, ApiError> {
        let response = self.client().confirm_mfa_enrollment(code).await?;
        self.current_user.set(Some(response.user));
        Ok(response.recovery_codes)
    }

    pub async fn disable_mfa(mut self, code: &str, password: &str) -> Result<(), ApiError> {
        let user = self.client().disable_mfa(code, password).await?;
        self.current_user.set(Some(user));
        Ok(())
    }

    pub fn needs_tutorial(&self) -> bool {
        self.current_user.read().as_ref().is_some_and(|user| !user.has_seen_tutorial)
    }

    /// BL-07: quem aceitou uma versão anterior dos Termos de Uso (ou nunca
    /// aceitou nenhuma, de uma conta criada antes de B13) precisa aceitar
    /// a vigente antes de continuar usando o app — ver ReacceptTermsPage.
    pub fn needs_terms_reaccept(&self) -> bool {
        self.current_user.read().as_ref().is_some_and(|user| {
            user.terms_version.as_deref() != Some(crate::pages::CURRENT_TERMS_VERSION)
        })
    }

    pub async fn accept_terms(mut self) -> Result<(), ApiError> {
        let user = self.client().accept_terms(crate::pages::CURRENT_TERMS_VERSION).await?;
        self.current_user.set(Some(user));
        Ok(())
    }

    pub async fn complete_tutorial(mut self) -> Result<(), ApiError> {
        let user = self.client().complete_tutorial().await?;
        self.current_user.set(Some(user));
        Ok(())
    }

    pub async fn update_account(
        self,
        account_id: Uuid,
        payload: &AccountUpdateRequest,
    ) -> Result<(), ApiError> {
        self.client().update_account(account_id, payload).await?;
        Ok(())
    }

    pub async fn delete_account(self, account_id: Uuid) -> Result<(), ApiError> {
        self.client().delete_account(account_id).await
    }

    pub async fn update_card(self, card_id: Uuid, payload: &CardUpdateRequest) -> Result<(), ApiError> {
        self.client().update_card(card_id, payload).await?;
        Ok(())
    }

    pub async fn delete_card(self, card_id: Uuid) -> Result<(), ApiError> {
        self.client().delete_card(card_id).await
    }

    pub async fn update_transaction(
        self,
        transaction_id: Uuid,
        payload: &TransactionUpdateRequest,
    ) -> Result<(), ApiError> {
        self.client().update_transaction(transaction_id, payload).await?;
        Ok(())
    }

    pub async fn delete_transaction(self, transaction_id: Uuid) -> Result<(), ApiError> {
        self.client().delete_transaction(transaction_id).await
    }
}
