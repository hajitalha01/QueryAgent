"""
Customer database connection tests.

The real PostgreSQL connection attempt is replaced by a fake (no customer database is needed):
host "good.example" with password "dbpass" succeeds, everything else fails the way a real
server would. Encryption, ownership and the HTTP behaviour are the real code.
"""
import pytest

from app.core.config import settings
from app.core.crypto import decrypt_secret
from app.models.database_connection import DatabaseConnection
from app.services.db_connection_service import ConnectionTestError

COMPANIES = "/api/v1/companies/"


@pytest.fixture(autouse=True)
def fake_postgres(monkeypatch):
    def fake(host, port, database, username, password, ssl_mode="prefer"):
        if host != "good.example":
            raise ConnectionTestError("Could not reach the database server. Check the host, port and firewall.")
        if password != "dbpass":
            raise ConnectionTestError("Authentication failed. Check the username and password.")
        return "PostgreSQL 16.2"

    monkeypatch.setattr("app.api.v1.database_connections.test_postgres_connection", fake)


@pytest.fixture
def company(client, signup_and_login):
    signup_and_login(client)
    return client.post(COMPANIES, json={"name": "Acme Traders"}).json()


def details(**over):
    body = {"name": "Main DB", "host": "good.example", "port": 5432, "database_name": "sales",
            "username": "readonly", "password": "dbpass", "ssl_mode": "require"}
    body.update(over)
    return body


def url(company, suffix=""):
    return f"{COMPANIES}{company['id']}/database{suffix}"


def test_no_connection_yet(client, company):
    assert client.get(url(company)).status_code == 404


def test_save_encrypts_the_password_and_never_returns_it(client, company, db_session):
    response = client.put(url(company), json=details())
    assert response.status_code == 201
    body = response.json()
    assert body["host"] == "good.example" and body["has_password"] is True
    assert "password" not in body and "dbpass" not in response.text

    row = db_session.query(DatabaseConnection).one()
    assert row.password_encrypted != "dbpass" and "dbpass" not in row.password_encrypted
    assert decrypt_secret(row.password_encrypted) == "dbpass"

    fetched = client.get(url(company))
    assert fetched.status_code == 200 and "dbpass" not in fetched.text


def test_update_keeps_the_password_when_it_is_left_empty(client, company, db_session):
    client.put(url(company), json=details())
    updated = client.put(url(company), json=details(name="Renamed", password=None))
    assert updated.status_code == 200 and updated.json()["name"] == "Renamed"
    assert decrypt_secret(db_session.query(DatabaseConnection).one().password_encrypted) == "dbpass"
    assert db_session.query(DatabaseConnection).count() == 1  # one connection per company


def test_a_failing_connection_is_not_saved(client, company, db_session):
    bad_host = client.put(url(company), json=details(host="unreachable.example"))
    assert bad_host.status_code == 400 and "Could not reach" in bad_host.json()["detail"]
    bad_pw = client.put(url(company), json=details(password="wrong"))
    assert bad_pw.status_code == 400 and "dbpass" not in bad_pw.text and "wrong" not in bad_pw.text
    assert db_session.query(DatabaseConnection).count() == 0


def test_password_is_required_for_a_new_connection(client, company):
    assert client.put(url(company), json=details(password=None)).status_code == 422


def test_test_endpoint(client, company):
    ok = client.post(url(company, "/test"), json={"host": "good.example", "port": 5432, "database_name": "sales", "username": "ro", "password": "dbpass"})
    assert ok.status_code == 200 and ok.json()["success"] is True and ok.json()["server_version"] == "PostgreSQL 16.2"

    bad = client.post(url(company, "/test"), json={"host": "good.example", "port": 5432, "database_name": "sales", "username": "ro", "password": "nope"})
    assert bad.status_code == 200 and bad.json()["success"] is False

    # nothing saved yet and no details sent
    assert client.post(url(company, "/test"), json={}).status_code == 422

    client.put(url(company), json=details())
    saved = client.post(url(company, "/test"), json={})
    assert saved.status_code == 200 and saved.json()["success"] is True


def test_delete_connection(client, company):
    client.put(url(company), json=details())
    assert client.delete(url(company)).status_code == 200
    assert client.get(url(company)).status_code == 404
    assert client.delete(url(company)).status_code == 404


def test_other_users_cannot_see_or_change_the_connection(make_client, signup_and_login, client, company):
    client.put(url(company), json=details())

    intruder = make_client()
    signup_and_login(intruder, "intruder@example.com", name="Intruder One")

    assert intruder.get(url(company)).status_code == 404
    assert intruder.put(url(company), json=details(name="Hacked")).status_code == 404
    assert intruder.post(url(company, "/test"), json={}).status_code == 404
    assert intruder.delete(url(company)).status_code == 404
    assert client.get(url(company)).json()["name"] == "Main DB"


def test_routes_need_login(make_client, client, company):
    anonymous = make_client()
    assert anonymous.get(url(company)).status_code == 401
    assert anonymous.put(url(company), json=details()).status_code == 401


def test_input_validation(client, company):
    assert client.put(url(company), json=details(port=0)).status_code == 422
    assert client.put(url(company), json=details(port=70000)).status_code == 422
    assert client.put(url(company), json=details(host="bad host!")).status_code == 422
    assert client.put(url(company), json=details(ssl_mode="bogus")).status_code == 422
    assert client.put(url(company), json=details(database_name="")).status_code == 422


def test_missing_encryption_key_gives_a_clear_error(client, company, monkeypatch):
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "")
    response = client.put(url(company), json=details())
    assert response.status_code == 503 and "ENCRYPTION_KEY" in response.json()["detail"]


def test_invalid_encryption_key_gives_a_clear_error_without_echoing_it(
    client, company, monkeypatch
):
    invalid_key = "not-a-valid-fernet-key"
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", invalid_key)

    response = client.put(url(company), json=details())

    assert response.status_code == 503
    assert "ENCRYPTION_KEY" in response.json()["detail"]
    assert invalid_key not in response.text


def test_validation_errors_do_not_echo_the_password(client, company):
    long_password = "secret-" + ("x" * 1000)
    response = client.put(url(company), json=details(password=long_password))

    assert response.status_code == 422
    assert long_password not in response.text
    for error in response.json()["detail"]:
        assert "input" not in error
        assert "ctx" not in error

    nul_password = "secret\x00value"
    response = client.put(url(company), json=details(password=nul_password))

    assert response.status_code == 422
    for error in response.json()["detail"]:
        assert "input" not in error
        assert "ctx" not in error

    # The test endpoint uses a different request schema and must behave the same.
    response = client.post(url(company, "/test"), json={"password": long_password})
    assert response.status_code == 422
    assert long_password not in response.text
    for error in response.json()["detail"]:
        assert "input" not in error
        assert "ctx" not in error


def test_ciphertext_and_plaintext_are_never_returned(client, company, db_session):
    saved = client.put(url(company), json=details())
    assert saved.status_code == 201

    row = db_session.query(DatabaseConnection).one()
    ciphertext = row.password_encrypted
    assert ciphertext != "dbpass"

    responses = [
        saved,
        client.get(url(company)),
        client.put(url(company), json=details(name="Renamed", password=None)),
    ]

    for response in responses:
        assert response.status_code in (200, 201)
        assert "dbpass" not in response.text
        assert ciphertext not in response.text
        assert "password_encrypted" not in response.text


def test_test_endpoint_never_returns_the_password(client, company):
    response = client.post(url(company, "/test"), json=details())

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert "dbpass" not in response.text
    assert "password" not in response.json()


def test_duplicate_create_race_returns_409(client, company, db_session, monkeypatch):
    assert client.put(url(company), json=details()).status_code == 201

    # Simulate the race: another request already inserted the row after this
    # request performed its application-level "does it exist?" check.
    monkeypatch.setattr(
        "app.api.v1.database_connections._get_connection",
        lambda db, company: None
    )

    response = client.put(url(company), json=details(name="Racing duplicate"))

    assert response.status_code == 409
    detail = response.json()["detail"].lower()
    assert "dbpass" not in detail
    assert "insert" not in detail
    assert "unique" not in detail
    assert "duplicate" not in detail
    assert db_session.query(DatabaseConnection).count() == 1


def test_duplicate_race_does_not_affect_another_company(client, company, monkeypatch):
    assert client.put(url(company), json=details()).status_code == 201

    second = client.post(COMPANIES, json={"name": "Second Company"}).json()
    assert client.put(url(second), json=details(name="Second DB")).status_code == 201

    with monkeypatch.context() as patcher:
        patcher.setattr(
            "app.api.v1.database_connections._get_connection",
            lambda db, company: None
        )
        assert client.put(url(company), json=details(name="Racing")).status_code == 409

    assert client.get(url(company)).json()["name"] == "Main DB"
    second_connection = client.get(url(second))
    assert second_connection.status_code == 200
    assert second_connection.json()["name"] == "Second DB"


def test_connection_timeout_is_a_controlled_api_response(client, company, monkeypatch):
    timeout_message = (
        "The database connection timed out. Check the host, port and network."
    )

    def timed_out(*_args, **_kwargs):
        raise ConnectionTestError(timeout_message)

    monkeypatch.setattr(
        "app.api.v1.database_connections.test_postgres_connection",
        timed_out
    )

    save = client.put(url(company), json=details())
    assert save.status_code == 400
    assert save.json()["detail"] == timeout_message

    tested = client.post(url(company, "/test"), json=details())
    assert tested.status_code == 200
    assert tested.json()["success"] is False
    assert tested.json()["message"] == timeout_message
