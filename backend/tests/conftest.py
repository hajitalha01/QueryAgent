
"""
Test setup. Tests run against a throw-away SQLite file in a temp folder, never against
your real queryagent_db, and never send real emails or connect to real customer databases.

Environment variables are set BEFORE the app is imported, so they win over backend/.env.
"""

import os
import tempfile

from cryptography.fernet import Fernet

_TMP = tempfile.mkdtemp(prefix="queryagent-tests-")

os.environ.update({
    "DATABASE_URL": f"sqlite:///{_TMP}/test.db",
    "SECRET_KEY": "test-secret-key-0123456789-0123456789-abcdefghij",
    "APP_ENV": "development",
    "RATE_LIMIT_ENABLED": "false",
    "EMAIL_BACKEND": "console",
    "SMTP_HOST": "",
    "SMTP_FROM_EMAIL": "",
    "ENCRYPTION_KEY": Fernet.generate_key().decode(),
    "FRONTEND_ORIGINS": "http://localhost:8080",
    "OTP_RESEND_COOLDOWN_SECONDS": "60",
    "OTP_MAX_ATTEMPTS": "5",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api.v1.conversations import reset_conversation_turn_guard  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.model.loader import reset_inference_gate  # noqa: E402
import app.models  # noqa: E402,F401


@pytest.fixture(autouse=True)
def fresh_database():
    Base.metadata.create_all(engine)
    limiter.reset()
    reset_inference_gate()
    reset_conversation_turn_guard()
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def make_client():
    """Factory: every client has its own cookie jar (= its own browser)."""
    clients = []

    def factory() -> TestClient:
        client = TestClient(fastapi_app)
        clients.append(client)
        return client

    yield factory

    for client in clients:
        client.close()


@pytest.fixture
def client(make_client):
    return make_client()


@pytest.fixture
def signup_and_login():
    """signup_and_login(client, email="a@example.com") -> user dict; the client is logged in."""

    def run(
        client,
        email="ali@example.com",
        username=None,
        password="Password123",
        name="Ali Khan",
    ):
        payload = {
            "full_name": name,
            "email": email,
            "password": password,
        }

        if username:
            payload["username"] = username

        created = client.post("/api/v1/auth/signup", json=payload)
        assert created.status_code == 201, created.text

        logged_in = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        assert logged_in.status_code == 200, logged_in.text

        return created.json()

    return run
