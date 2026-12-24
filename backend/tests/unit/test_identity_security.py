from app.modules.identity.security import generate_session_token, hash_password, hash_token, verify_password


def test_hash_password_round_trip():
    hashed = hash_password("correct-password")
    assert verify_password("correct-password", hashed)


def test_verify_password_rejects_wrong_password():
    hashed = hash_password("correct-password")
    assert not verify_password("wrong-password", hashed)


def test_hash_password_does_not_store_plaintext():
    assert hash_password("secret") != "secret"


def test_generate_session_token_is_unique():
    assert generate_session_token() != generate_session_token()


def test_hash_token_is_deterministic():
    token = generate_session_token()
    assert hash_token(token) == hash_token(token)


def test_hash_token_differs_for_different_tokens():
    assert hash_token("token-a") != hash_token("token-b")
