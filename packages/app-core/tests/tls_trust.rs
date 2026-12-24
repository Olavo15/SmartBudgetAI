//! Prova, com o backend real rodando HTTPS (ver
//! backend/scripts/generate_dev_certs.sh e `uvicorn --ssl-keyfile/--ssl-certfile`),
//! que `ApiClient::new_with_trusted_ca` — o mesmo caminho de código usado
//! pelo app desktop (apps/desktop/src/main.rs) — valida de verdade o
//! certificado da CA local e consegue completar uma chamada autenticada.
//! Requer o backend rodando em https://127.0.0.1:8010; ignorado se não
//! estiver.

use app_core::ApiClient;

const BASE_URL: &str = "https://127.0.0.1:8010/api/v1";
const CA_PEM: &[u8] = include_bytes!("../../../backend/certs/ca.crt");

#[tokio::test]
async fn trusted_ca_client_completes_real_https_login() {
    let client = ApiClient::new_with_trusted_ca(BASE_URL, CA_PEM)
        .expect("falha ao construir o cliente com a CA local confiada");

    let email = format!("rust-tls-{}@example.com", uuid::Uuid::new_v4());
    let password = "s3nha-forte-123Aa1!";

    // BL-07: precisa bater com app_modules.identity.schemas.CURRENT_TERMS_VERSION
    // no backend (e com app-ui's pages::legal::CURRENT_TERMS_VERSION) — um
    // valor desatualizado é recusado (422) desde a validação de versão
    // vigente dos Termos de Uso.
    let registered = match client.register(&email, password, "Rust TLS Test", "2").await {
        Ok(user) => user,
        Err(err) => panic!("registro falhou (backend HTTPS rodando em {BASE_URL}?): {err}"),
    };
    assert_eq!(registered.email, email);

    let login = client.login(&email, password).await.expect("login falhou");
    assert!(!login.mfa_required);
    assert!(login.access_token.is_some());
}

#[tokio::test]
async fn client_without_trusted_ca_rejects_the_self_signed_certificate() {
    let client = ApiClient::new(BASE_URL);
    let err = client.me().await.expect_err("deveria falhar a verificação de TLS sem a CA confiada");
    assert!(matches!(err, app_core::ApiError::Network(_)));
}
