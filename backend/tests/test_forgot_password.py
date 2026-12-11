from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.core.config import settings
from app.core.rate_limit import limiter
from app.models.password_reset_otp import PasswordResetOTP

API = "/api/v1/auth"
GENERIC = "If an account matches, a verification code has been sent to its email address."


@pytest.fixture
def sent(monkeypatch):
    """Captures the emails the backend would send. Each item: (email, code)."""
    box = []
    monkeypatch.setattr("app.api.v1.auth.send_otp_email", lambda email, name, otp, minutes: box.append((email, otp)))
    return box


@pytest.fixture
def user(client, signup_and_login):
    signup_and_login(client, "ali@example.com", "ali_k")
    client.post(f"{API}/logout")
    return {"email": "ali@example.com", "username": "ali_k"}


def wrong_code(code: str) -> str:
    return "".join(str((int(c) + 1) % 10) for c in code)


def test_same_answer_for_known_and_unknown_accounts(client, user, sent):
    known = client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    unknown = client.post(f"{API}/forgot-password", json={"identifier": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json() == {"message": GENERIC}
    assert len(sent) == 1 and sent[0][0] == user["email"]


def test_otp_is_never_returned_by_the_api(client, user, sent):
    response = client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    assert sent[0][1] not in response.text


def test_account_can_be_found_by_username(client, user, sent):
    client.post(f"{API}/forgot-password", json={"identifier": "ALI_K"})
    assert len(sent) == 1 and sent[0][0] == user["email"]


def test_full_reset_flow_and_one_time_use(client, user, sent):
    client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    code = sent[0][1]
    assert len(code) == settings.OTP_LENGTH and code.isdigit()

    verified = client.post(f"{API}/verify-otp", json={"identifier": user["email"], "otp": code})
    assert verified.status_code == 200
    token = verified.json()["reset_token"]

    # the code works only once
    assert client.post(f"{API}/verify-otp", json={"identifier": user["email"], "otp": code}).status_code == 400

    reset = client.post(f"{API}/reset-password", json={"identifier": user["email"], "reset_token": token, "new_password": "BrandNew789"})
    assert reset.status_code == 200

    # the reset token works only once
    again = client.post(f"{API}/reset-password", json={"identifier": user["email"], "reset_token": token, "new_password": "Another12345"})
    assert again.status_code == 400

    assert client.post(f"{API}/login", json={"email": user["email"], "password": "Password123"}).status_code == 401
    assert client.post(f"{API}/login", json={"email": user["email"], "password": "BrandNew789"}).status_code == 200


def test_reset_needs_a_verified_token(client, user, sent):
    client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    response = client.post(f"{API}/reset-password", json={"identifier": user["email"], "reset_token": "x" * 43, "new_password": "BrandNew789"})
    assert response.status_code == 400
    assert client.post(f"{API}/login", json={"email": user["email"], "password": "Password123"}).status_code == 200


def test_wrong_code_and_attempt_limit(client, user, sent):
    client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    code = sent[0][1]

    for _ in range(settings.OTP_MAX_ATTEMPTS):
        assert client.post(f"{API}/verify-otp", json={"identifier": user["email"], "otp": wrong_code(code)}).status_code == 400

    # after too many wrong guesses even the right code is dead
    assert client.post(f"{API}/verify-otp", json={"identifier": user["email"], "otp": code}).status_code == 400


def test_unknown_account_gets_the_same_verify_error(client, user, sent):
    response = client.post(f"{API}/verify-otp", json={"identifier": "nobody@example.com", "otp": "123456"})
    assert response.status_code == 400
    assert response.json()["detail"] == "The verification code is invalid or has expired."


def test_resend_cooldown_sends_only_one_email(client, user, sent):
    client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    second = client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    assert second.status_code == 200 and second.json() == {"message": GENERIC}
    assert len(sent) == 1


def test_new_code_invalidates_the_old_one(client, user, sent, db_session):
    client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    old_code = sent[0][1]

    # simulate that the cooldown has passed
    db_session.execute(update(PasswordResetOTP).values(created_at=datetime.now(timezone.utc) - timedelta(minutes=5)))
    db_session.commit()

    client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    assert len(sent) == 2
    if old_code == sent[1][1]:
        pytest.skip("the new random code happened to equal the old one")
    assert client.post(f"{API}/verify-otp", json={"identifier": user["email"], "otp": old_code}).status_code == 400
    assert client.post(f"{API}/verify-otp", json={"identifier": user["email"], "otp": sent[1][1]}).status_code == 200


def test_expired_code_is_rejected(client, user, sent, db_session):
    client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    db_session.execute(update(PasswordResetOTP).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    db_session.commit()
    assert client.post(f"{API}/verify-otp", json={"identifier": user["email"], "otp": sent[0][1]}).status_code == 400


def test_code_is_stored_hashed(client, user, sent, db_session):
    client.post(f"{API}/forgot-password", json={"identifier": user["email"]})
    row = db_session.query(PasswordResetOTP).one()
    assert sent[0][1] not in row.otp_hash and len(row.otp_hash) == 64


def test_input_validation(client, user, sent):
    assert client.post(f"{API}/verify-otp", json={"identifier": user["email"], "otp": "abcdef"}).status_code == 422
    assert client.post(f"{API}/forgot-password", json={"identifier": "a"}).status_code == 422
    assert client.post(f"{API}/reset-password", json={"identifier": user["email"], "reset_token": "x" * 43, "new_password": "short"}).status_code == 422


def test_request_rate_limit_per_client(client, user, sent, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    limiter.reset()
    codes = [client.post(f"{API}/forgot-password", json={"identifier": "nobody@example.com"}).status_code for _ in range(12)]
    assert codes[:10] == [200] * 10
    assert 429 in codes[10:]
