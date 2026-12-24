use std::sync::{Arc, RwLock};
use std::time::Duration;

use serde::de::DeserializeOwned;
use uuid::Uuid;

use crate::error::ApiError;
use crate::types::*;

const REQUEST_TIMEOUT: Duration = Duration::from_secs(15);

/// A14: o SmartAI pode encadear até `MAX_TOOL_ROUNDS + 1` chamadas ao
/// modelo no servidor (ver `backend/app/modules/smartai/orchestrator.py`),
/// cada uma com até `ollama_request_timeout_seconds` (60s por padrão) —
/// até 240s no pior caso. Usar o `REQUEST_TIMEOUT` padrão de 15s nessa
/// chamada específica fazia o cliente desistir e mostrar "Falha de rede"
/// bem antes do servidor sequer terminar de pensar.
const CHAT_REQUEST_TIMEOUT: Duration = Duration::from_secs(250);

/// Cliente HTTP para a API do SmartBudget AI, compartilhado entre os
/// alvos web (Wasm), desktop e mobile do Dioxus.
#[derive(Clone)]
pub struct ApiClient {
    base_url: String,
    http: reqwest::Client,
    token: Arc<RwLock<Option<String>>>,
    on_unauthorized: Arc<RwLock<Option<Box<dyn FnMut()>>>>,
}

impl ApiClient {
    pub fn new(base_url: impl Into<String>) -> Self {
        Self {
            base_url: base_url.into(),
            http: Self::build_http_client(),
            token: Arc::new(RwLock::new(None)),
            on_unauthorized: Arc::new(RwLock::new(None)),
        }
    }

    /// `ClientBuilder::timeout()` (timeout padrão para todas as chamadas do
    /// cliente) não existe no alvo Wasm — por isso aplicamos o timeout por
    /// requisição em `send`/`send_no_content` via `RequestBuilder::timeout()`,
    /// que funciona nos três alvos (no Wasm, a implementação de `reqwest`
    /// usa `AbortController` por baixo dos panos). Aqui no builder,
    /// configuramos também como padrão do cliente nos alvos nativos —
    /// redundante com o per-request, mas documenta a intenção e cobre
    /// qualquer chamada que algum dia só passe pelo `http` cru sem passar
    /// por `send`/`send_no_content`.
    #[cfg(not(target_arch = "wasm32"))]
    fn build_http_client() -> reqwest::Client {
        reqwest::Client::builder().timeout(REQUEST_TIMEOUT).build().unwrap_or_default()
    }

    #[cfg(target_arch = "wasm32")]
    fn build_http_client() -> reqwest::Client {
        reqwest::Client::new()
    }

    /// Variante usada pelo app nativo (desktop) em desenvolvimento: confia
    /// explicitamente numa CA local (gerada por
    /// backend/scripts/generate_dev_certs.sh) para validar de verdade o
    /// certificado autoassinado do backend, em vez de desligar a validação
    /// de TLS. Em produção, com um certificado emitido por uma CA pública,
    /// basta usar `ApiClient::new` normalmente — esta função só existe por
    /// causa da CA de desenvolvimento.
    #[cfg(not(target_arch = "wasm32"))]
    pub fn new_with_trusted_ca(base_url: impl Into<String>, ca_pem: &[u8]) -> Result<Self, ApiError> {
        let cert = reqwest::Certificate::from_pem(ca_pem)
            .map_err(|err| ApiError::Network(format!("certificado de CA inválido: {err}")))?;
        let http = reqwest::Client::builder()
            .add_root_certificate(cert)
            .timeout(REQUEST_TIMEOUT)
            .build()
            .map_err(|err| ApiError::Network(err.to_string()))?;
        Ok(Self {
            base_url: base_url.into(),
            http,
            token: Arc::new(RwLock::new(None)),
            on_unauthorized: Arc::new(RwLock::new(None)),
        })
    }

    /// No navegador (Wasm), o `fetch` usado por baixo dos panos segue
    /// sempre a confiança de certificados do próprio navegador — não dá
    /// para injetar uma CA customizada. Mantido para a chamada em
    /// `app-ui` poder ser incondicional entre as plataformas; o aviso de
    /// certificado autoassinado no navegador é esperado e documentado em
    /// apps/web/README.md.
    #[cfg(target_arch = "wasm32")]
    pub fn new_with_trusted_ca(base_url: impl Into<String>, _ca_pem: &[u8]) -> Result<Self, ApiError> {
        Ok(Self::new(base_url))
    }

    pub fn set_token(&self, token: Option<String>) {
        if let Ok(mut guard) = self.token.write() {
            *guard = token;
        }
    }

    pub fn token(&self) -> Option<String> {
        self.token.read().ok().and_then(|guard| guard.clone())
    }

    /// Registra um callback disparado quando qualquer chamada recebe 401
    /// (sessão expirada/revogada) — usado por `ApiState` para deslogar o
    /// usuário automaticamente em vez de deixá-lo preso numa tela de erro.
    pub fn set_on_unauthorized(&self, callback: impl FnMut() + 'static) {
        if let Ok(mut guard) = self.on_unauthorized.write() {
            *guard = Some(Box::new(callback));
        }
    }

    fn handle_unauthorized(&self) {
        self.set_token(None);
        // Tira o callback do lock antes de chamá-lo (e devolve depois): se o
        // callback algum dia fizer uma chamada de rede que também receba
        // 401, chamar `handle_unauthorized` de novo enquanto o lock de
        // escrita ainda está preso aqui causaria deadlock silencioso
        // (std::sync::RwLock não é reentrante).
        let mut callback = self.on_unauthorized.write().ok().and_then(|mut guard| guard.take());
        if let Some(callback) = callback.as_mut() {
            callback();
        }
        if let Some(callback) = callback {
            if let Ok(mut guard) = self.on_unauthorized.write() {
                *guard = Some(callback);
            }
        }
    }

    fn url(&self, path: &str) -> String {
        format!("{}{}", self.base_url, path)
    }

    async fn send<T: DeserializeOwned>(&self, builder: reqwest::RequestBuilder) -> Result<T, ApiError> {
        self.send_with_timeout(builder, REQUEST_TIMEOUT).await
    }

    async fn send_with_timeout<T: DeserializeOwned>(
        &self,
        builder: reqwest::RequestBuilder,
        timeout: Duration,
    ) -> Result<T, ApiError> {
        let builder = match self.token() {
            Some(token) => builder.bearer_auth(token),
            None => builder,
        };
        let builder = builder.timeout(timeout);

        let response = builder.send().await?;
        let status = response.status();
        let body = response.text().await.unwrap_or_default();

        if status.is_success() {
            serde_json::from_str(&body).map_err(|_| ApiError::Unexpected {
                status: status.as_u16(),
                body,
            })
        } else {
            let api_error = ApiError::from_body(status.as_u16(), &body);
            // A7: só derruba a sessão local quando o CÓDIGO (não o status
            // HTTP cru) diz que é a sessão em si que está inválida — outros
            // 401 (ex.: código de MFA errado ao tentar desativar o MFA, que
            // antes também usava 401) não têm mais esse código e não devem
            // deslogar o usuário sem nenhuma mensagem.
            if api_error.is_session_expired() {
                self.handle_unauthorized();
            }
            Err(api_error)
        }
    }

    async fn send_no_content(&self, builder: reqwest::RequestBuilder) -> Result<(), ApiError> {
        let builder = match self.token() {
            Some(token) => builder.bearer_auth(token),
            None => builder,
        };
        let builder = builder.timeout(REQUEST_TIMEOUT);

        let response = builder.send().await?;
        let status = response.status();
        if status.is_success() {
            Ok(())
        } else {
            let body = response.text().await.unwrap_or_default();
            let api_error = ApiError::from_body(status.as_u16(), &body);
            if api_error.is_session_expired() {
                self.handle_unauthorized();
            }
            Err(api_error)
        }
    }

    // --- Identity ---

    pub async fn register(
        &self,
        email: &str,
        password: &str,
        name: &str,
        terms_version: &str,
    ) -> Result<UserResponse, ApiError> {
        let payload = RegisterRequest {
            email: email.to_string(),
            password: password.to_string(),
            name: name.to_string(),
            terms_version: terms_version.to_string(),
        };
        self.send(self.http.post(self.url("/auth/register")).json(&payload)).await
    }

    pub async fn export_my_data(&self) -> Result<serde_json::Value, ApiError> {
        self.send(self.http.get(self.url("/auth/me/export"))).await
    }

    pub async fn accept_terms(&self, terms_version: &str) -> Result<UserResponse, ApiError> {
        let payload = AcceptTermsRequest { terms_version: terms_version.to_string() };
        self.send(self.http.post(self.url("/auth/me/accept-terms")).json(&payload)).await
    }

    pub async fn delete_my_account(&self, payload: &AccountDeletionRequest) -> Result<(), ApiError> {
        self.send_no_content(self.http.delete(self.url("/auth/me")).json(payload)).await
    }

    pub async fn login(&self, email: &str, password: &str) -> Result<LoginResponse, ApiError> {
        let payload = LoginRequest {
            email: email.to_string(),
            password: password.to_string(),
        };
        self.send(self.http.post(self.url("/auth/login")).json(&payload)).await
    }

    pub async fn verify_mfa(&self, challenge_token: &str, code: &str) -> Result<SessionResponse, ApiError> {
        let payload = MfaVerifyRequest {
            challenge_token: challenge_token.to_string(),
            code: code.to_string(),
        };
        self.send(self.http.post(self.url("/auth/mfa/verify")).json(&payload)).await
    }

    pub async fn me(&self) -> Result<UserResponse, ApiError> {
        self.send(self.http.get(self.url("/auth/me"))).await
    }

    pub async fn update_profile(&self, payload: &UpdateProfileRequest) -> Result<UserResponse, ApiError> {
        self.send(self.http.patch(self.url("/auth/me")).json(payload)).await
    }

    pub async fn change_password(&self, payload: &ChangePasswordRequest) -> Result<UserResponse, ApiError> {
        self.send(self.http.post(self.url("/auth/change-password")).json(payload)).await
    }

    pub async fn logout(&self) -> Result<(), ApiError> {
        self.send_no_content(self.http.post(self.url("/auth/logout"))).await
    }

    /// A8: variante que usa um token EXPLÍCITO em vez do estado interno do
    /// cliente (`self.token()`) — usada por `ApiState::logout` (packages/
    /// app-ui/src/api_state.rs), que limpa o token local imediatamente (a
    /// UI não deve ficar travada esperando a rede) e só DEPOIS dispara esta
    /// chamada em segundo plano. Se ela lesse `self.token()` no momento em
    /// que a future realmente roda, o token já teria sido limpo e a
    /// chamada sairia sem Authorization — o servidor nunca saberia qual
    /// sessão revogar.
    pub async fn revoke_session(&self, token: &str) -> Result<(), ApiError> {
        let builder = self.http.post(self.url("/auth/logout")).bearer_auth(token).timeout(REQUEST_TIMEOUT);
        let response = builder.send().await?;
        let status = response.status();
        if status.is_success() {
            Ok(())
        } else {
            let body = response.text().await.unwrap_or_default();
            Err(ApiError::from_body(status.as_u16(), &body))
        }
    }

    pub async fn logout_all_devices(&self) -> Result<(), ApiError> {
        self.send_no_content(self.http.post(self.url("/auth/logout-all-devices"))).await
    }

    pub async fn start_mfa_enrollment(&self, password: &str) -> Result<MfaEnrollStartResponse, ApiError> {
        let payload = MfaEnrollStartRequest { password: password.to_string() };
        self.send(self.http.post(self.url("/auth/mfa/enroll/start")).json(&payload)).await
    }

    pub async fn confirm_mfa_enrollment(&self, code: &str) -> Result<MfaEnrollConfirmResponse, ApiError> {
        let payload = MfaEnrollConfirmRequest { code: code.to_string() };
        self.send(self.http.post(self.url("/auth/mfa/enroll/confirm")).json(&payload)).await
    }

    pub async fn disable_mfa(&self, code: &str, password: &str) -> Result<UserResponse, ApiError> {
        let payload = MfaDisableRequest { code: code.to_string(), password: password.to_string() };
        self.send(self.http.post(self.url("/auth/mfa/disable")).json(&payload)).await
    }

    pub async fn complete_tutorial(&self) -> Result<UserResponse, ApiError> {
        self.send(self.http.post(self.url("/auth/tutorial-complete"))).await
    }

    pub async fn start_password_reset(
        &self,
        payload: &PasswordResetStartRequest,
    ) -> Result<PasswordResetStartResponse, ApiError> {
        self.send(self.http.post(self.url("/auth/password-reset/start")).json(payload)).await
    }

    pub async fn confirm_password_reset(
        &self,
        payload: &PasswordResetConfirmRequest,
    ) -> Result<UserResponse, ApiError> {
        self.send(self.http.post(self.url("/auth/password-reset/confirm")).json(payload)).await
    }

    // --- Accounts ---

    pub async fn list_accounts(&self) -> Result<Vec<AccountResponse>, ApiError> {
        self.send(self.http.get(self.url("/accounts"))).await
    }

    pub async fn create_account(&self, payload: &AccountCreateRequest) -> Result<AccountResponse, ApiError> {
        self.send(self.http.post(self.url("/accounts")).json(payload)).await
    }

    pub async fn update_account(
        &self,
        account_id: Uuid,
        payload: &AccountUpdateRequest,
    ) -> Result<AccountResponse, ApiError> {
        self.send(self.http.patch(self.url(&format!("/accounts/{account_id}"))).json(payload)).await
    }

    pub async fn delete_account(&self, account_id: Uuid) -> Result<(), ApiError> {
        self.send_no_content(self.http.delete(self.url(&format!("/accounts/{account_id}")))).await
    }

    pub async fn account_balance(&self, account_id: Uuid) -> Result<AccountBalanceResponse, ApiError> {
        self.send(self.http.get(self.url(&format!("/accounts/{account_id}/balance")))).await
    }

    // --- Transactions ---

    pub async fn list_categories(&self) -> Result<Vec<CategoryResponse>, ApiError> {
        self.send(self.http.get(self.url("/categories"))).await
    }

    pub async fn create_category(&self, payload: &CategoryCreateRequest) -> Result<CategoryResponse, ApiError> {
        self.send(self.http.post(self.url("/categories")).json(payload)).await
    }

    pub async fn list_transactions(&self) -> Result<Vec<TransactionResponse>, ApiError> {
        self.send(self.http.get(self.url("/transactions"))).await
    }

    pub async fn record_expense(&self, payload: &ExpenseCreateRequest) -> Result<TransactionResponse, ApiError> {
        self.send(self.http.post(self.url("/transactions/expenses")).json(payload)).await
    }

    pub async fn record_income(&self, payload: &IncomeCreateRequest) -> Result<TransactionResponse, ApiError> {
        self.send(self.http.post(self.url("/transactions/incomes")).json(payload)).await
    }

    pub async fn record_transfer(&self, payload: &TransferCreateRequest) -> Result<TransactionResponse, ApiError> {
        self.send(self.http.post(self.url("/transactions/transfers")).json(payload)).await
    }

    pub async fn reconcile_transaction(&self, transaction_id: Uuid) -> Result<TransactionResponse, ApiError> {
        self.send(self.http.post(self.url(&format!("/transactions/{transaction_id}/reconcile"))))
            .await
    }

    /// A19: único jeito de voltar a editar/excluir uma transação conciliada.
    pub async fn unreconcile_transaction(&self, transaction_id: Uuid) -> Result<TransactionResponse, ApiError> {
        self.send(self.http.post(self.url(&format!("/transactions/{transaction_id}/unreconcile"))))
            .await
    }

    pub async fn update_transaction(
        &self,
        transaction_id: Uuid,
        payload: &TransactionUpdateRequest,
    ) -> Result<TransactionResponse, ApiError> {
        self.send(self.http.patch(self.url(&format!("/transactions/{transaction_id}"))).json(payload))
            .await
    }

    pub async fn delete_transaction(&self, transaction_id: Uuid) -> Result<(), ApiError> {
        self.send_no_content(self.http.delete(self.url(&format!("/transactions/{transaction_id}"))))
            .await
    }

    // --- Dashboard ---

    pub async fn dashboard(&self) -> Result<DashboardResponse, ApiError> {
        self.send(self.http.get(self.url("/dashboard"))).await
    }

    // --- Notifications ---

    pub async fn list_notifications(&self) -> Result<Vec<NotificationResponse>, ApiError> {
        self.send(self.http.get(self.url("/notifications"))).await
    }

    pub async fn mark_notification_read(&self, notification_id: Uuid) -> Result<NotificationResponse, ApiError> {
        self.send(self.http.post(self.url(&format!("/notifications/{notification_id}/read")))).await
    }

    pub async fn get_notification_preferences(&self) -> Result<NotificationPreferenceResponse, ApiError> {
        self.send(self.http.get(self.url("/notifications/preferences"))).await
    }

    pub async fn update_notification_preferences(
        &self,
        payload: &NotificationPreferenceUpdateRequest,
    ) -> Result<NotificationPreferenceResponse, ApiError> {
        self.send(self.http.put(self.url("/notifications/preferences")).json(payload)).await
    }

    // --- Planning ---

    pub async fn planning_summary(&self, month: chrono::NaiveDate) -> Result<MonthSummaryResponse, ApiError> {
        self.send(
            self.http
                .get(self.url("/planning/summary"))
                .query(&[("month", month.to_string())]),
        )
        .await
    }

    pub async fn set_budget(&self, payload: &BudgetSetRequest) -> Result<MonthSummaryResponse, ApiError> {
        self.send(self.http.post(self.url("/planning/budgets")).json(payload)).await
    }

    pub async fn delete_budget(&self, budget_id: Uuid) -> Result<(), ApiError> {
        self.send_no_content(self.http.delete(self.url(&format!("/planning/budgets/{budget_id}")))).await
    }

    pub async fn list_goals(&self) -> Result<Vec<GoalResponse>, ApiError> {
        self.send(self.http.get(self.url("/planning/goals"))).await
    }

    pub async fn create_goal(&self, payload: &GoalCreateRequest) -> Result<GoalResponse, ApiError> {
        self.send(self.http.post(self.url("/planning/goals")).json(payload)).await
    }

    pub async fn delete_goal(&self, goal_id: Uuid) -> Result<(), ApiError> {
        self.send_no_content(self.http.delete(self.url(&format!("/planning/goals/{goal_id}")))).await
    }

    pub async fn add_contribution(
        &self,
        goal_id: Uuid,
        payload: &ContributionCreateRequest,
    ) -> Result<GoalResponse, ApiError> {
        self.send(
            self.http
                .post(self.url(&format!("/planning/goals/{goal_id}/contributions")))
                .json(payload),
        )
        .await
    }

    pub async fn undo_last_contribution(&self, goal_id: Uuid) -> Result<GoalResponse, ApiError> {
        self.send(self.http.delete(self.url(&format!("/planning/goals/{goal_id}/contributions/latest")))).await
    }

    // --- SmartAI ---

    pub async fn get_current_conversation(&self) -> Result<ConversationResponse, ApiError> {
        self.send(self.http.get(self.url("/ai/conversations/current"))).await
    }

    pub async fn list_messages(&self, conversation_id: Uuid) -> Result<Vec<MessageResponse>, ApiError> {
        self.send(self.http.get(self.url(&format!("/ai/conversations/{conversation_id}/messages"))))
            .await
    }

    pub async fn send_chat_message(
        &self,
        conversation_id: Uuid,
        payload: &MessageCreateRequest,
    ) -> Result<MessageResponse, ApiError> {
        self.send_with_timeout(
            self.http
                .post(self.url(&format!("/ai/conversations/{conversation_id}/messages")))
                .json(payload),
            CHAT_REQUEST_TIMEOUT,
        )
        .await
    }

    // --- Debts ---

    pub async fn list_debts(&self) -> Result<Vec<DebtResponse>, ApiError> {
        self.send(self.http.get(self.url("/debts"))).await
    }

    pub async fn create_debt(&self, payload: &DebtCreateRequest) -> Result<DebtResponse, ApiError> {
        self.send(self.http.post(self.url("/debts")).json(payload)).await
    }

    pub async fn list_debt_installments(&self, debt_id: Uuid) -> Result<Vec<DebtInstallmentResponse>, ApiError> {
        self.send(self.http.get(self.url(&format!("/debts/{debt_id}/installments")))).await
    }

    pub async fn cancel_debt(&self, debt_id: Uuid) -> Result<DebtResponse, ApiError> {
        self.send(self.http.post(self.url(&format!("/debts/{debt_id}/cancel")))).await
    }

    // --- Obligations ---

    pub async fn list_obligations(&self) -> Result<Vec<ObligationResponse>, ApiError> {
        self.send(self.http.get(self.url("/obligations"))).await
    }

    pub async fn create_obligation(&self, payload: &ObligationCreateRequest) -> Result<ObligationResponse, ApiError> {
        self.send(self.http.post(self.url("/obligations")).json(payload)).await
    }

    pub async fn cancel_obligation(&self, obligation_id: Uuid) -> Result<ObligationResponse, ApiError> {
        self.send(self.http.post(self.url(&format!("/obligations/{obligation_id}/cancel")))).await
    }

    pub async fn list_recurring_rules(&self) -> Result<Vec<RecurringRuleResponse>, ApiError> {
        self.send(self.http.get(self.url("/recurring-rules"))).await
    }

    pub async fn create_recurring_rule(
        &self,
        payload: &RecurringRuleCreateRequest,
    ) -> Result<RecurringRuleResponse, ApiError> {
        // BL-05: o backend já gera a primeira ocorrência (due_date ==
        // start_date) na mesma chamada que cria a regra — não é mais
        // preciso um segundo POST para `/generate` logo em seguida.
        self.send(self.http.post(self.url("/recurring-rules")).json(payload)).await
    }

    /// Gera ocorrências além da primeira (que create_recurring_rule já
    /// gera) — usado para antecipar meses futuros sem esperar o job
    /// diário (ver backend/app/scheduler.py).
    pub async fn generate_recurring_occurrences(
        &self,
        rule_id: Uuid,
        payload: &GenerateOccurrencesRequest,
    ) -> Result<Vec<ObligationResponse>, ApiError> {
        self.send(self.http.post(self.url(&format!("/recurring-rules/{rule_id}/generate"))).json(payload)).await
    }

    pub async fn end_recurring_rule(
        &self,
        rule_id: Uuid,
        payload: &RecurringRuleEndRequest,
    ) -> Result<RecurringRuleResponse, ApiError> {
        self.send(self.http.post(self.url(&format!("/recurring-rules/{rule_id}/end"))).json(payload)).await
    }

    // --- Cards ---

    pub async fn list_cards(&self) -> Result<Vec<CardResponse>, ApiError> {
        self.send(self.http.get(self.url("/cards"))).await
    }

    pub async fn create_card(&self, payload: &CardCreateRequest) -> Result<CardResponse, ApiError> {
        self.send(self.http.post(self.url("/cards")).json(payload)).await
    }

    pub async fn update_card(&self, card_id: Uuid, payload: &CardUpdateRequest) -> Result<CardResponse, ApiError> {
        self.send(self.http.patch(self.url(&format!("/cards/{card_id}"))).json(payload)).await
    }

    pub async fn delete_card(&self, card_id: Uuid) -> Result<(), ApiError> {
        self.send_no_content(self.http.delete(self.url(&format!("/cards/{card_id}")))).await
    }

    pub async fn card_overview(&self, card_id: Uuid) -> Result<CardOverviewResponse, ApiError> {
        self.send(self.http.get(self.url(&format!("/cards/{card_id}/overview")))).await
    }

    pub async fn list_card_invoices(&self, card_id: Uuid) -> Result<Vec<InvoiceResponse>, ApiError> {
        self.send(self.http.get(self.url(&format!("/cards/{card_id}/invoices")))).await
    }

    pub async fn list_invoice_installments(
        &self,
        invoice_id: Uuid,
    ) -> Result<Vec<CardInstallmentResponse>, ApiError> {
        self.send(self.http.get(self.url(&format!("/cards/invoices/{invoice_id}/installments"))))
            .await
    }

    pub async fn register_card_purchase(
        &self,
        card_id: Uuid,
        payload: &CardPurchaseCreateRequest,
    ) -> Result<CardPurchaseResponse, ApiError> {
        self.send(self.http.post(self.url(&format!("/cards/{card_id}/purchases"))).json(payload))
            .await
    }

    pub async fn reverse_card_purchase(&self, purchase_id: Uuid) -> Result<CardPurchaseResponse, ApiError> {
        self.send(self.http.post(self.url(&format!("/cards/purchases/{purchase_id}/reverse"))))
            .await
    }

    // --- Payments ---

    pub async fn list_payments(&self) -> Result<Vec<PaymentResponse>, ApiError> {
        self.send(self.http.get(self.url("/payments"))).await
    }

    pub async fn create_payment(&self, payload: &PaymentCreateRequest) -> Result<PaymentResponse, ApiError> {
        self.send(self.http.post(self.url("/payments")).json(payload)).await
    }

    pub async fn reverse_payment(&self, payment_id: Uuid) -> Result<PaymentResponse, ApiError> {
        self.send(self.http.post(self.url(&format!("/payments/{payment_id}/reverse")))).await
    }

    // --- Reports ---

    pub async fn net_worth_history(&self, months: u32) -> Result<Vec<NetWorthHistoryPoint>, ApiError> {
        self.send(
            self.http
                .get(self.url("/reports/net-worth-history"))
                .query(&[("months", months.to_string())]),
        )
        .await
    }

    pub async fn reports_overview(&self, months: u32) -> Result<ReportsOverviewResponse, ApiError> {
        self.send(
            self.http
                .get(self.url("/reports/overview"))
                .query(&[("months", months.to_string())]),
        )
        .await
    }

    // --- Memory ---

    pub async fn list_memory_facts(&self) -> Result<Vec<MemoryFactResponse>, ApiError> {
        self.send(self.http.get(self.url("/memory/facts"))).await
    }

    pub async fn remember_fact(&self, payload: &MemoryFactCreateRequest) -> Result<MemoryFactResponse, ApiError> {
        self.send(self.http.post(self.url("/memory/facts")).json(payload)).await
    }

    pub async fn forget_fact(&self, fact_id: Uuid) -> Result<(), ApiError> {
        self.send_no_content(self.http.delete(self.url(&format!("/memory/facts/{fact_id}"))))
            .await
    }

    // --- Behavior ---

    pub async fn recurring_patterns(&self, months: u32) -> Result<Vec<RecurringPatternResponse>, ApiError> {
        self.send(
            self.http
                .get(self.url("/behavior/recurring-patterns"))
                .query(&[("months", months.to_string())]),
        )
        .await
    }

    pub async fn category_habits(&self, months: u32) -> Result<Vec<CategoryHabitResponse>, ApiError> {
        self.send(
            self.http
                .get(self.url("/behavior/category-habits"))
                .query(&[("months", months.to_string())]),
        )
        .await
    }

    // --- Predictions ---

    pub async fn forecast_next_month(&self) -> Result<MonthForecastResponse, ApiError> {
        self.send(self.http.get(self.url("/predictions/forecast"))).await
    }

    // --- Feedback ---

    pub async fn list_feedback(&self) -> Result<Vec<FeedbackResponse>, ApiError> {
        self.send(self.http.get(self.url("/feedback"))).await
    }

    pub async fn submit_feedback(&self, payload: &FeedbackCreateRequest) -> Result<FeedbackResponse, ApiError> {
        self.send(self.http.post(self.url("/feedback")).json(payload)).await
    }

    // --- Categorization ---

    pub async fn suggest_category(
        &self,
        description: &str,
    ) -> Result<Option<CategorySuggestionResponse>, ApiError> {
        self.send(
            self.http
                .get(self.url("/categorization/suggest"))
                .query(&[("description", description)]),
        )
        .await
    }

    pub async fn recategorize_transaction(
        &self,
        transaction_id: Uuid,
        category_id: Uuid,
    ) -> Result<TransactionResponse, ApiError> {
        self.send(
            self.http
                .post(self.url(&format!("/transactions/{transaction_id}/recategorize")))
                .json(&RecategorizeRequest { category_id }),
        )
        .await
    }

    // --- Knowledge ---

    pub async fn latest_indicators(&self) -> Result<Vec<EconomicIndicatorResponse>, ApiError> {
        self.send(self.http.get(self.url("/knowledge/indicators"))).await
    }

    pub async fn search_knowledge(&self, query: &str) -> Result<Vec<KnowledgeSearchResultResponse>, ApiError> {
        self.send(self.http.get(self.url("/knowledge/search")).query(&[("q", query)])).await
    }

    // --- Evaluation ---

    pub async fn evaluation_summary(&self) -> Result<EvaluationSummaryResponse, ApiError> {
        self.send(self.http.get(self.url("/evaluation/summary"))).await
    }
}
