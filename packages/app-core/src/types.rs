use chrono::{DateTime, NaiveDate, Utc};
use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use uuid::Uuid;

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct RegisterRequest {
    pub email: String,
    pub password: String,
    pub name: String,
    pub terms_version: String,
}

// BL-07: quem aceitou uma versão antiga dos Termos (User.terms_version
// divergente de CURRENT_TERMS_VERSION) precisa aceitar a vigente — ver
// ReacceptTermsPage.
#[derive(Debug, Clone, Serialize)]
pub struct AcceptTermsRequest {
    pub terms_version: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct UpdateProfileRequest {
    pub name: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ChangePasswordRequest {
    pub current_password: String,
    pub new_password: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct LoginRequest {
    pub email: String,
    pub password: String,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct UserResponse {
    pub id: Uuid,
    pub email: String,
    pub name: Option<String>,
    pub is_active: bool,
    pub mfa_enabled: bool,
    pub has_seen_tutorial: bool,
    pub terms_version: Option<String>,
    pub terms_accepted_at: Option<DateTime<Utc>>,
}

#[derive(Debug, Clone, Serialize, Default)]
pub struct AccountDeletionRequest {
    pub password: String,
    pub code: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct SessionResponse {
    pub access_token: String,
    pub token_type: String,
    pub user: UserResponse,
}

/// Resultado da etapa 1 do login. Quando `mfa_required` é true, não há
/// `access_token` ainda — é preciso chamar `/auth/mfa/verify` com o
/// `challenge_token` e o código TOTP.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct LoginResponse {
    pub mfa_required: bool,
    pub access_token: Option<String>,
    pub challenge_token: Option<String>,
    pub user: UserResponse,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct MfaVerifyRequest {
    pub challenge_token: String,
    pub code: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct MfaEnrollStartRequest {
    pub password: String,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct MfaEnrollStartResponse {
    pub secret: String,
    pub provisioning_uri: String,
    pub qr_code_data_uri: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct MfaEnrollConfirmRequest {
    pub code: String,
}

/// `recovery_codes` só vem preenchido nesta resposta — é a única vez que os
/// códigos de recuperação existem em texto puro (ver backend
/// `MfaEnrollConfirmResponse`).
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct MfaEnrollConfirmResponse {
    pub user: UserResponse,
    pub recovery_codes: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct MfaDisableRequest {
    pub code: String,
    pub password: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Default)]
pub struct PasswordResetStartRequest {
    pub email: String,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct PasswordResetStartResponse {
    pub message: String,
    pub dev_token: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Default)]
pub struct PasswordResetConfirmRequest {
    pub token: String,
    pub new_password: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum AccountType {
    Asset,
    Liability,
    Equity,
    Income,
    Expense,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct AccountCreateRequest {
    pub name: String,
    #[serde(rename = "type")]
    pub kind: AccountType,
    pub currency: String,
    /// B10 (ponto 3): "Quanto você tem hoje?" — lançado contra a conta de
    /// patrimônio inicial do usuário (ver backend LedgerService.create_account).
    pub initial_balance: Option<Decimal>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct AccountResponse {
    pub id: Uuid,
    pub name: String,
    #[serde(rename = "type")]
    pub kind: AccountType,
    pub currency: String,
    pub is_active: bool,
    // A16: GET /accounts já traz o saldo de cada conta — elimina a
    // chamada HTTP por conta que a tela de Contas fazia antes.
    pub balance: Decimal,
}

#[derive(Debug, Clone, PartialEq, Serialize, Default)]
pub struct AccountUpdateRequest {
    pub name: Option<String>,
    pub is_active: Option<bool>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct AccountBalanceResponse {
    pub account_id: Uuid,
    pub balance: Decimal,
    pub currency: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum TransactionKind {
    Income,
    Expense,
    Transfer,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum CategoryKind {
    Income,
    Expense,
}

#[derive(Debug, Clone, Serialize)]
pub struct CategoryCreateRequest {
    pub name: String,
    pub kind: CategoryKind,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CategoryResponse {
    pub id: Uuid,
    pub name: String,
    pub kind: CategoryKind,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ExpenseCreateRequest {
    pub description: String,
    pub occurred_on: NaiveDate,
    pub amount: Decimal,
    pub from_account_id: Uuid,
    pub expense_account_id: Uuid,
    pub category_id: Option<Uuid>,
    pub currency: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct IncomeCreateRequest {
    pub description: String,
    pub occurred_on: NaiveDate,
    pub amount: Decimal,
    pub to_account_id: Uuid,
    pub income_account_id: Uuid,
    pub category_id: Option<Uuid>,
    pub currency: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct TransferCreateRequest {
    pub description: String,
    pub occurred_on: NaiveDate,
    pub amount: Decimal,
    pub from_account_id: Uuid,
    pub to_account_id: Uuid,
    pub currency: String,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct TransactionResponse {
    pub id: Uuid,
    pub journal_entry_id: Uuid,
    pub category_id: Option<Uuid>,
    pub kind: TransactionKind,
    pub is_reconciled: bool,
    pub description: String,
    pub occurred_on: NaiveDate,
    pub amount: Decimal,
    pub currency: String,
    pub category_name: Option<String>,
    pub account_label: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Default)]
pub struct TransactionUpdateRequest {
    pub description: Option<String>,
    pub occurred_on: Option<NaiveDate>,
    pub amount: Option<Decimal>,
    pub category_id: Option<Uuid>,
    pub clear_category: bool,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct NetWorthByType {
    pub asset: Decimal,
    pub liability: Decimal,
    pub net_worth: Decimal,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct UpcomingItem {
    pub kind: String,
    pub id: Uuid,
    pub name: String,
    pub amount: Decimal,
    pub due_date: NaiveDate,
    pub is_overdue: bool,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct OpenInvoicesSummary {
    pub total: Decimal,
    pub card_count: u32,
    pub next_due_date: Option<NaiveDate>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CashflowWeek {
    pub week_label: String,
    pub start_date: NaiveDate,
    pub amount: Decimal,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct DashboardResponse {
    pub net_worth: NetWorthByType,
    pub month_income: Decimal,
    pub month_expense: Decimal,
    pub open_invoices: OpenInvoicesSummary,
    pub cashflow_weeks: Vec<CashflowWeek>,
    pub upcoming: Vec<UpcomingItem>,
    pub overdue_count: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum NotificationKind {
    DueSoon,
    Overdue,
    NegativeBalanceRisk,
    BudgetOver,
    BudgetNear,
    SpendingTrendUp,
    MonthClosed,
    GoalOffTrack,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct NotificationResponse {
    pub id: Uuid,
    pub kind: NotificationKind,
    pub title: String,
    pub message: String,
    pub due_date: Option<NaiveDate>,
    pub is_read: bool,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct NotificationPreferenceResponse {
    pub due_soon_horizon_days: i32,
    pub negative_balance_threshold: Decimal,
    pub enabled: bool,
    pub weekly_enabled: bool,
    pub monthly_enabled: bool,
    pub max_alerts_per_day: i32,
    pub quiet_hours_start: Option<i32>,
    pub quiet_hours_end: Option<i32>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Default)]
pub struct NotificationPreferenceUpdateRequest {
    pub due_soon_horizon_days: Option<i32>,
    pub negative_balance_threshold: Option<Decimal>,
    pub enabled: Option<bool>,
    pub weekly_enabled: Option<bool>,
    pub monthly_enabled: Option<bool>,
    pub max_alerts_per_day: Option<i32>,
    pub quiet_hours_start: Option<i32>,
    pub quiet_hours_end: Option<i32>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum BudgetStatus {
    Ok,
    Warning,
    Over,
}

#[derive(Debug, Clone, Serialize)]
pub struct BudgetSetRequest {
    pub category_id: Uuid,
    pub month: NaiveDate,
    pub budgeted_amount: Decimal,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CategoryBudgetResponse {
    pub budget_id: Uuid,
    pub category_id: Uuid,
    pub category_name: String,
    pub budgeted_amount: Decimal,
    pub spent: Decimal,
    pub status: BudgetStatus,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct MonthSummaryResponse {
    pub month: NaiveDate,
    pub budgeted_total: Decimal,
    pub spent_total: Decimal,
    pub available: Decimal,
    pub percent_used: Decimal,
    pub categories: Vec<CategoryBudgetResponse>,
    // BL-06: despesas do mês sem categoria — ver backend/app/modules/planning/schemas.py.
    pub uncategorized_spent: Decimal,
}

#[derive(Debug, Clone, Serialize)]
pub struct GoalCreateRequest {
    pub name: String,
    pub target_amount: Decimal,
    pub target_date: Option<NaiveDate>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ContributionCreateRequest {
    pub amount: Decimal,
    pub contributed_on: NaiveDate,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct GoalResponse {
    pub id: Uuid,
    pub name: String,
    pub target_amount: Decimal,
    pub current_amount: Decimal,
    pub target_date: Option<NaiveDate>,
    pub projected_completion: Option<NaiveDate>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct ConversationResponse {
    pub id: Uuid,
    pub title: String,
    pub created_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize)]
pub struct MessageCreateRequest {
    pub content: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum MessageRole {
    User,
    Assistant,
    Tool,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct ToolCallInfo {
    pub name: String,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct MessageResponse {
    pub id: Uuid,
    pub role: MessageRole,
    pub content: String,
    pub tool_calls: Vec<ToolCallInfo>,
    pub created_at: DateTime<Utc>,
}

// --- Debts ---

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum DebtStatus {
    Active,
    Settled,
    Canceled,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum InstallmentStatus {
    Pending,
    Paid,
    // BL-04: liberado ao cancelar uma dívida sem parcelas pagas.
    Canceled,
}

#[derive(Debug, Clone, Serialize)]
pub struct DebtCreateRequest {
    pub name: String,
    pub principal_amount: Decimal,
    pub number_of_installments: i32,
    pub first_due_date: NaiveDate,
    /// A15: só obrigatória quando `is_pre_existing` for `false`.
    pub cash_account_id: Option<Uuid>,
    pub liability_account_id: Uuid,
    pub total_interest: Decimal,
    pub interest_rate: Option<Decimal>,
    pub interest_expense_account_id: Option<Uuid>,
    pub currency: String,
    pub contracted_on: Option<NaiveDate>,
    pub is_pre_existing: bool,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct DebtResponse {
    pub id: Uuid,
    pub name: String,
    pub principal_amount: Decimal,
    pub interest_rate: Option<Decimal>,
    pub status: DebtStatus,
    pub liability_account_id: Uuid,
    pub interest_expense_account_id: Option<Uuid>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct DebtInstallmentResponse {
    pub id: Uuid,
    pub installment_number: i32,
    pub due_date: NaiveDate,
    pub principal_component: Decimal,
    pub interest_component: Decimal,
    pub status: InstallmentStatus,
}

// --- Obligations ---

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ObligationStatus {
    Pending,
    Paid,
    Overdue,
    Canceled,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum RecurrenceFrequency {
    Monthly,
}

#[derive(Debug, Clone, Serialize)]
pub struct ObligationCreateRequest {
    pub name: String,
    pub amount: Decimal,
    pub due_date: NaiveDate,
    pub expense_account_id: Uuid,
    pub liability_account_id: Uuid,
    pub currency: String,
    // BL-06: sem isto, uma obrigação nunca contava no orçamento da categoria.
    pub category_id: Option<Uuid>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct ObligationResponse {
    pub id: Uuid,
    pub name: String,
    pub amount: Decimal,
    pub due_date: NaiveDate,
    pub status: ObligationStatus,
    pub recurring_rule_id: Option<Uuid>,
    pub liability_account_id: Uuid,
    pub category_id: Option<Uuid>,
}

#[derive(Debug, Clone, Serialize)]
pub struct RecurringRuleCreateRequest {
    pub name: String,
    pub amount: Decimal,
    pub frequency: RecurrenceFrequency,
    pub start_date: NaiveDate,
    pub expense_account_id: Uuid,
    pub liability_account_id: Uuid,
    pub end_date: Option<NaiveDate>,
    // BL-06: sem isto, uma conta recorrente nunca contava no orçamento da categoria.
    pub category_id: Option<Uuid>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct RecurringRuleResponse {
    pub id: Uuid,
    pub name: String,
    pub amount: Decimal,
    pub frequency: RecurrenceFrequency,
    pub start_date: NaiveDate,
    pub end_date: Option<NaiveDate>,
    pub expense_account_id: Uuid,
    pub liability_account_id: Uuid,
    pub category_id: Option<Uuid>,
}

#[derive(Debug, Clone, Serialize)]
pub struct GenerateOccurrencesRequest {
    pub up_to: NaiveDate,
    pub currency: String,
}

// BL-05: encerra uma conta recorrente — grava `end_date` e cancela as
// ocorrências futuras já geradas antes do corte (ver
// ObligationService.end_rule).
#[derive(Debug, Clone, Serialize)]
pub struct RecurringRuleEndRequest {
    pub end_date: NaiveDate,
}

// --- Cards ---

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum InvoiceStatus {
    Open,
    Closed,
    Paid,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum CardInstallmentStatus {
    Pending,
    Paid,
    Canceled,
}

#[derive(Debug, Clone, Serialize)]
pub struct CardCreateRequest {
    pub name: String,
    pub credit_limit: Decimal,
    pub closing_day: i32,
    pub due_day: i32,
    pub liability_account_id: Uuid,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CardResponse {
    pub id: Uuid,
    pub name: String,
    pub credit_limit: Decimal,
    pub closing_day: i32,
    pub due_day: i32,
    pub liability_account_id: Uuid,
    pub is_active: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Default)]
pub struct CardUpdateRequest {
    pub name: Option<String>,
    pub credit_limit: Option<Decimal>,
    pub closing_day: Option<i32>,
    pub due_day: Option<i32>,
    pub is_active: Option<bool>,
}

#[derive(Debug, Clone, Serialize)]
pub struct CardPurchaseCreateRequest {
    pub description: String,
    pub purchase_date: NaiveDate,
    pub total_amount: Decimal,
    pub expense_account_id: Uuid,
    pub installments_count: i32,
    pub currency: String,
    // BL-06: sem isto, uma compra de cartão nunca contava no orçamento da categoria.
    pub category_id: Option<Uuid>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CardPurchaseResponse {
    pub id: Uuid,
    pub description: String,
    pub purchase_date: NaiveDate,
    pub total_amount: Decimal,
    pub is_reversed: bool,
    pub category_id: Option<Uuid>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct InvoiceResponse {
    pub id: Uuid,
    pub period_start: NaiveDate,
    pub closing_date: NaiveDate,
    pub due_date: NaiveDate,
    pub status: InvoiceStatus,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CardInstallmentResponse {
    pub id: Uuid,
    pub installment_number: i32,
    pub amount: Decimal,
    pub due_date: NaiveDate,
    pub status: CardInstallmentStatus,
    pub purchase_id: Uuid,
    pub purchase_description: String,
    pub purchase_date: NaiveDate,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CardOverviewResponse {
    pub card: CardResponse,
    pub current_invoice: Option<InvoiceResponse>,
    pub current_invoice_outstanding: Decimal,
    pub available_limit: Decimal,
    pub future_installments_total: Decimal,
    pub next_invoice_total: Decimal,
}

// --- Payments ---

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PaymentTargetType {
    Obligation,
    DebtInstallment,
    Invoice,
}

#[derive(Debug, Clone, Serialize)]
pub struct AllocationRequest {
    pub target_type: PaymentTargetType,
    pub target_id: Uuid,
    pub amount: Decimal,
}

#[derive(Debug, Clone, Serialize)]
pub struct PaymentCreateRequest {
    pub description: String,
    pub paid_on: NaiveDate,
    pub source_account_id: Uuid,
    pub allocations: Vec<AllocationRequest>,
    pub currency: String,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct AllocationResponse {
    pub target_type: PaymentTargetType,
    pub target_id: Uuid,
    pub amount: Decimal,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct PaymentResponse {
    pub id: Uuid,
    pub description: String,
    pub paid_on: NaiveDate,
    pub source_account_id: Uuid,
    pub total_amount: Decimal,
    pub allocations: Vec<AllocationResponse>,
    pub reversed_at: Option<DateTime<Utc>>,
}

// --- Reports ---

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct NetWorthHistoryPoint {
    pub month: NaiveDate,
    pub asset: Decimal,
    pub liability: Decimal,
    pub net_worth: Decimal,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct MonthlyTotals {
    pub month: NaiveDate,
    pub income: Decimal,
    pub expense: Decimal,
    pub surplus: Decimal,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CategorySpend {
    pub category: String,
    pub amount: Decimal,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct Highlight {
    pub title: String,
    pub detail: String,
    pub tone: String,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct ReportsOverviewResponse {
    pub months: Vec<MonthlyTotals>,
    pub category_breakdown: Vec<CategorySpend>,
    pub highlights: Vec<Highlight>,
}

// --- Memory ---

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct MemoryFactCreateRequest {
    pub kind: String,
    pub key: String,
    pub value: String,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct MemoryFactResponse {
    pub id: Uuid,
    pub kind: String,
    pub key: String,
    pub value: String,
    pub source: String,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

// --- Behavior ---

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum TrendDirection {
    Up,
    Down,
    Stable,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct RecurringPatternResponse {
    pub description: String,
    pub category_name: Option<String>,
    pub occurrences: i64,
    pub average_amount: Decimal,
    pub typical_day_of_month: i32,
    pub last_occurred_on: NaiveDate,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CategoryHabitResponse {
    pub category_name: String,
    pub average_amount: Decimal,
    pub current_month_amount: Decimal,
    pub trend: TrendDirection,
}

// --- Predictions ---

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct ForecastPointResponse {
    pub expected: Decimal,
    pub lower: Decimal,
    pub upper: Decimal,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct MonthForecastResponse {
    pub horizon_month: NaiveDate,
    pub basis_months: i32,
    pub income: Option<ForecastPointResponse>,
    pub expense: Option<ForecastPointResponse>,
    pub projected_net_worth: Option<ForecastPointResponse>,
    pub insufficient_history: bool,
}

// --- Feedback ---

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FeedbackRating {
    Helpful,
    NotHelpful,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct FeedbackCreateRequest {
    pub subject_type: String,
    pub subject_key: String,
    pub rating: FeedbackRating,
    pub comment: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct FeedbackResponse {
    pub id: Uuid,
    pub subject_type: String,
    pub subject_key: String,
    pub rating: FeedbackRating,
    pub comment: Option<String>,
    pub created_at: DateTime<Utc>,
}

// --- Categorization ---

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CategorySuggestionResponse {
    pub category_id: Uuid,
    pub category_name: String,
    pub confidence: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct RecategorizeRequest {
    pub category_id: Uuid,
}

// --- Knowledge ---

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct EconomicIndicatorResponse {
    pub series_code: String,
    pub series_name: String,
    pub reference_date: NaiveDate,
    pub value: Decimal,
    pub unit: String,
    pub source: String,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct KnowledgeSearchResultResponse {
    pub content: String,
    pub document_title: String,
    pub source: String,
    pub url: Option<String>,
    pub published_at: Option<NaiveDate>,
    pub rank: f64,
}

// --- Evaluation ---

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct ForecastAccuracyResponse {
    pub horizon_month: NaiveDate,
    pub predicted_income: Option<Decimal>,
    pub actual_income: Decimal,
    pub income_error_pct: Option<Decimal>,
    pub predicted_expense: Option<Decimal>,
    pub actual_expense: Decimal,
    pub expense_error_pct: Option<Decimal>,
    pub predicted_net_worth: Option<Decimal>,
    pub actual_net_worth: Decimal,
    pub net_worth_error_pct: Option<Decimal>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct CategorizationAccuracyResponse {
    pub evaluated_count: i64,
    pub matched_count: i64,
    pub accuracy_pct: Option<Decimal>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct FeedbackQualityResponse {
    pub subject_type: String,
    pub helpful_count: i64,
    pub not_helpful_count: i64,
    pub helpful_ratio_pct: Option<Decimal>,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct EvaluationSummaryResponse {
    pub forecast_accuracy: Vec<ForecastAccuracyResponse>,
    pub categorization_accuracy: CategorizationAccuracyResponse,
    pub feedback_quality: Vec<FeedbackQualityResponse>,
}
