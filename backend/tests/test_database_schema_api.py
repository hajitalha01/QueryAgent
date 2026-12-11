import pytest

from app.services import schema_metadata_service
from app.services.schema_introspection_service import (
    SchemaIntrospectionError,
    fingerprint_schema,
)


def _metadata():
    return {
        "format_version": 1,
        "schemas": [
            {
                "name": "public",
                "tables": [
                    {
                        "schema": "public",
                        "name": "customers",
                        "type": "table",
                        "columns": [
                            {
                                "name": "id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "default": None,
                                "primary_key": True,
                                "ordinal_position": 1,
                            },
                            {
                                "name": "email",
                                "data_type": "VARCHAR(255)",
                                "nullable": False,
                                "default": None,
                                "primary_key": False,
                                "ordinal_position": 2,
                            },
                        ],
                        "primary_key": {
                            "name": "customers_pkey",
                            "columns": ["id"],
                        },
                        "foreign_keys": [],
                        "indexes": [
                            {
                                "name": "customers_pkey",
                                "columns": ["id"],
                                "unique": True,
                                "primary": True,
                            }
                        ],
                    },
                    {
                        "schema": "public",
                        "name": "orders",
                        "type": "table",
                        "columns": [
                            {
                                "name": "id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "default": None,
                                "primary_key": True,
                                "ordinal_position": 1,
                            },
                            {
                                "name": "customer_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "default": None,
                                "primary_key": False,
                                "ordinal_position": 2,
                            },
                        ],
                        "primary_key": {
                            "name": "orders_pkey",
                            "columns": ["id"],
                        },
                        "foreign_keys": [
                            {
                                "name": "orders_customer_id_fkey",
                                "constrained_columns": ["customer_id"],
                                "referred_schema": "public",
                                "referred_table": "customers",
                                "referred_columns": ["id"],
                            }
                        ],
                        "indexes": [
                            {
                                "name": "orders_pkey",
                                "columns": ["id"],
                                "unique": True,
                                "primary": True,
                            }
                        ],
                    },
                ],
            }
        ],
        "relationships": [
            {
                "name": "orders_customer_id_fkey",
                "source_schema": "public",
                "source_table": "orders",
                "source_columns": ["customer_id"],
                "target_schema": "public",
                "target_table": "customers",
                "target_columns": ["id"],
            }
        ],
    }


@pytest.fixture(autouse=True)
def fake_postgres(monkeypatch):
    def fake(
        host,
        port,
        database,
        username,
        password,
        ssl_mode="prefer",
    ):
        if password != "dbpass":
            raise AssertionError("unexpected password")
        return "PostgreSQL 16.2"

    monkeypatch.setattr(
        "app.api.v1.database_connections.test_postgres_connection",
        fake,
    )


def _create_connection(client, signup_and_login):
    signup_and_login(client)
    company = client.post(
        "/api/v1/companies/",
        json={"name": "Acme Traders"},
    ).json()

    saved = client.put(
        f"/api/v1/companies/{company['id']}/database",
        json={
            "name": "Customer DB",
            "db_type": "postgresql",
            "host": "good.example",
            "port": 5432,
            "database_name": "customer_db",
            "username": "reader",
            "password": "dbpass",
            "ssl_mode": "require",
        },
    )
    assert saved.status_code == 201, saved.text

    return company


def _patch_introspection(monkeypatch, document=None):
    document = document or _metadata()

    def introspect(connection):
        return document, fingerprint_schema(document)

    monkeypatch.setattr(
        "app.api.v1.database_connections.introspect_connection",
        introspect,
    )
    monkeypatch.setattr(
        schema_metadata_service,
        "introspect_connection",
        introspect,
    )

    return document


def test_schema_api_introspect_refresh_retrieve_and_summary(
    client,
    signup_and_login,
    monkeypatch,
):
    company = _create_connection(client, signup_and_login)
    document = _patch_introspection(monkeypatch)
    base = f"/api/v1/companies/{company['id']}/database"

    assert client.get(f"{base}/schema").status_code == 404
    assert client.get(f"{base}/schema/summary").status_code == 404

    introspected = client.post(f"{base}/schema/introspect")
    assert introspected.status_code == 200, introspected.text
    payload = introspected.json()
    assert payload["connection_id"]
    assert payload["company_id"] == company["id"]
    assert payload["fingerprint"] == fingerprint_schema(document)
    assert payload["schemas"][0]["name"] == "public"
    assert payload["schemas"][0]["tables"][0]["schema"] == "public"
    assert payload["summary"]["table_count"] == 2
    assert payload["summary"]["relationship_count"] == 1

    refreshed = client.post(f"{base}/schema/refresh")
    assert refreshed.status_code == 200, refreshed.text
    refreshed_payload = refreshed.json()
    assert refreshed_payload["status"] == "created"
    assert refreshed_payload["schema_version"] == 1
    assert refreshed_payload["previous_fingerprint"] is None
    assert refreshed_payload["changes"]["tables_added"] == 2

    stored = client.get(f"{base}/schema")
    assert stored.status_code == 200, stored.text
    stored_payload = stored.json()
    assert stored_payload["fingerprint"] == fingerprint_schema(document)
    assert stored_payload["schema_version"] == 1
    assert stored_payload["summary"]["table_count"] == 2
    assert stored_payload["relationships"][0]["source_table"] == "orders"

    summary = client.get(f"{base}/schema/summary")
    assert summary.status_code == 200, summary.text
    assert summary.json()["summary"] == stored_payload["summary"]

    unchanged = client.post(f"{base}/schema/refresh")
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["status"] == "unchanged"
    assert unchanged.json()["schema_version"] == 1

    for response in (introspected, refreshed, stored, summary, unchanged):
        body = response.text.lower()
        assert "dbpass" not in body
        assert "password" not in body
        assert "good.example" not in body
        assert "customer_db" not in body


def test_schema_api_requires_company_ownership(
    make_client,
    signup_and_login,
    monkeypatch,
):
    owner = make_client()
    company = _create_connection(owner, signup_and_login)
    _patch_introspection(monkeypatch)
    base = f"/api/v1/companies/{company['id']}/database"

    assert owner.post(f"{base}/schema/refresh").status_code == 200

    intruder = make_client()
    signup_and_login(intruder, email="intruder@example.com")

    assert intruder.get(f"{base}/schema").status_code == 404
    assert intruder.get(f"{base}/schema/summary").status_code == 404
    assert intruder.post(f"{base}/schema/introspect").status_code == 404
    assert intruder.post(f"{base}/schema/refresh").status_code == 404

    anonymous = make_client()
    assert anonymous.get(f"{base}/schema").status_code == 401
    assert anonymous.post(f"{base}/schema/refresh").status_code == 401


def test_failed_refresh_keeps_previous_snapshot(
    client,
    signup_and_login,
    monkeypatch,
):
    company = _create_connection(client, signup_and_login)
    _patch_introspection(monkeypatch)
    base = f"/api/v1/companies/{company['id']}/database"

    created = client.post(f"{base}/schema/refresh")
    assert created.status_code == 200
    old_fingerprint = created.json()["fingerprint"]

    def fail(connection):
        raise SchemaIntrospectionError("The customer database schema could not be inspected.")

    monkeypatch.setattr(schema_metadata_service, "introspect_connection", fail)

    failed = client.post(f"{base}/schema/refresh")
    assert failed.status_code == 400
    assert "Traceback" not in failed.text

    stored = client.get(f"{base}/schema")
    assert stored.status_code == 200
    assert stored.json()["fingerprint"] == old_fingerprint


def test_changing_connection_target_clears_schema_metadata(
    client,
    signup_and_login,
    monkeypatch,
):
    company = _create_connection(client, signup_and_login)
    _patch_introspection(monkeypatch)
    base = f"/api/v1/companies/{company['id']}/database"

    assert client.post(f"{base}/schema/refresh").status_code == 200
    assert client.get(f"{base}/schema").status_code == 200

    updated = client.put(
        base,
        json={
            "name": "Customer DB",
            "db_type": "postgresql",
            "host": "new.example",
            "port": 5432,
            "database_name": "customer_db",
            "username": "reader",
            "password": "dbpass",
            "ssl_mode": "require",
        },
    )
    assert updated.status_code == 200, updated.text

    assert client.get(f"{base}/schema").status_code == 404
