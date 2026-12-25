"""
Customer PostgreSQL connection for a company.

Routes (all require login and ownership of the company):

  GET    /companies/{company_id}/database        saved connection (never the password)
  PUT    /companies/{company_id}/database        create or update (tests the connection first)
  POST   /companies/{company_id}/database/test   test details (or the saved connection)
  DELETE /companies/{company_id}/database        remove the connection

Schema metadata routes (metadata only, never customer rows):

  POST   /companies/{company_id}/database/schema/introspect
  POST   /companies/{company_id}/database/schema/refresh
  GET    /companies/{company_id}/database/schema
  GET    /companies/{company_id}/database/schema/summary

The password is encrypted with Fernet before it is stored and is never sent
back to the browser.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_owned_company
from app.core.crypto import (
    EncryptionError,
    EncryptionNotConfigured,
    decrypt_secret,
    encrypt_secret
)
from app.core.rate_limit import rate_limit_key
from app.db.session import get_db
from app.models.company import Company
from app.models.database_connection import DatabaseConnection
from app.models.user import User
from app.schemas.auth import MessageResponse
from app.schemas.database_connection import (
    DatabaseConnectionResponse,
    DatabaseConnectionSave,
    DatabaseConnectionTestRequest,
    DatabaseConnectionTestResponse
)
from app.schemas.database_schema import (
    SchemaIntrospectionResponse,
    SchemaMetadataResponse,
    SchemaRefreshResponse,
    SchemaStoredSummaryResponse,
    schema_document
)
from app.services.conversation_service import (
    invalidate_schema_anchors_for_connection,
)
from app.services.customer_database_service import (
    CustomerDatabaseConnectionError
)
from app.services.db_connection_service import (
    ConnectionTestError,
    test_postgres_connection
)
from app.services.schema_file_storage import (
    delete_schema_file,
    ensure_initial_schema_file,
    reset_schema_file,
    write_initial_schema_file
)
from app.services.schema_introspection_service import (
    SchemaIntrospectionError,
    summarize_schema
)
from app.services.schema_metadata_service import (
    SchemaRefreshError,
    delete_schema_snapshot,
    get_schema_snapshot,
    introspect_connection,
    refresh_schema
)


router = APIRouter(
    prefix="/companies/{company_id}/database",
    tags=["Customer database"]
)


def _to_response(connection: DatabaseConnection) -> DatabaseConnectionResponse:
    return DatabaseConnectionResponse(
        id=str(connection.id),
        company_id=str(connection.company_id),
        name=connection.name,
        db_type=connection.db_type,
        host=connection.host,
        port=connection.port,
        database_name=connection.database_name,
        username=connection.username,
        ssl_mode=connection.ssl_mode,
        has_password=bool(connection.password_encrypted),
        last_tested_at=connection.last_tested_at,
        last_test_ok=connection.last_test_ok,
        created_at=connection.created_at,
        updated_at=connection.updated_at
    )


def _get_connection(db: Session, company: Company) -> DatabaseConnection | None:
    return db.scalar(
        select(DatabaseConnection).where(
            DatabaseConnection.company_id == company.id
        )
    )


def _saved_password(connection: DatabaseConnection) -> str:
    try:
        return decrypt_secret(connection.password_encrypted)

    except EncryptionNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The server encryption key (ENCRYPTION_KEY) is not configured."
        ) from exc

    except EncryptionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The saved password cannot be read. Enter the password again."
        ) from exc


@router.get("", response_model=DatabaseConnectionResponse)
def get_database_connection(
    company: Company = Depends(get_owned_company),
    db: Session = Depends(get_db)
):
    connection = _get_connection(db, company)

    if connection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No database is connected to this company"
        )

    return _to_response(connection)


@router.post("/test", response_model=DatabaseConnectionTestResponse)
def test_database_connection(
    data: DatabaseConnectionTestRequest | None = None,
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Stops the endpoint being used as a port scanner
    rate_limit_key("db-test", str(current_user.id), 20, 60)

    data = data or DatabaseConnectionTestRequest()
    saved = _get_connection(db, company)

    host = data.host or (saved.host if saved else None)
    port = data.port or (saved.port if saved else 5432)
    database_name = data.database_name or (saved.database_name if saved else None)
    username = data.username or (saved.username if saved else None)
    ssl_mode = data.ssl_mode or (saved.ssl_mode if saved else "verify-full")
    password = data.password

    if password is None and saved is not None:
        password = _saved_password(saved)

    if not (host and database_name and username and password):
        raise HTTPException(
            status_code=422,
            detail="Host, database name, username and password are required"
        )

    try:
        version = test_postgres_connection(
            host, port, database_name, username, password, ssl_mode
        )

    except ConnectionTestError as exc:
        if saved is not None and data.host is None:
            saved.last_tested_at = datetime.now(timezone.utc)
            saved.last_test_ok = False
            db.commit()

        return DatabaseConnectionTestResponse(
            success=False,
            message=str(exc)
        )

    if saved is not None and data.host is None:
        saved.last_tested_at = datetime.now(timezone.utc)
        saved.last_test_ok = True
        db.commit()

    return DatabaseConnectionTestResponse(
        success=True,
        message="Connection successful",
        server_version=version
    )


@router.put("", response_model=DatabaseConnectionResponse)
def save_database_connection(
    data: DatabaseConnectionSave,
    response: Response,
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    rate_limit_key("db-test", str(current_user.id), 20, 60)

    connection = _get_connection(db, company)

    password = data.password

    if password is None:
        if connection is None:
            raise HTTPException(
                status_code=422,
                detail="Password is required"
            )

        password = _saved_password(connection)

    # A connection is only saved when it actually works
    try:
        test_postgres_connection(
            data.host,
            data.port,
            data.database_name,
            data.username,
            password,
            data.ssl_mode
        )

    except ConnectionTestError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc)
        ) from exc

    try:
        encrypted_password = encrypt_secret(password)

    except EncryptionNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The server encryption key (ENCRYPTION_KEY) is not configured."
        ) from exc

    now = datetime.now(timezone.utc)

    target_changed = (
        connection is not None
        and (
            connection.host != data.host
            or connection.port != data.port
            or connection.database_name != data.database_name
            or connection.username != data.username
            or connection.ssl_mode != data.ssl_mode
        )
    )

    created_connection = connection is None

    if connection is None:
        connection = DatabaseConnection(company_id=company.id)
        db.add(connection)
        response.status_code = status.HTTP_201_CREATED

    connection.name = data.name
    connection.db_type = data.db_type
    connection.host = data.host
    connection.port = data.port
    connection.database_name = data.database_name
    connection.username = data.username
    connection.password_encrypted = encrypted_password
    connection.ssl_mode = data.ssl_mode
    connection.last_tested_at = now
    connection.last_test_ok = True

    # A snapshot describes the old server/database. It must not be shown as if
    # it belonged to the new target after the connection is repointed, and
    # existing conversations must require an explicit re-anchor even when the
    # new target happens to have an identical schema shape.
    if target_changed:
        delete_schema_snapshot(db, connection.id)
        invalidate_schema_anchors_for_connection(
            db,
            company_id=company.id,
            connection_id=connection.id,
        )

    try:
        db.commit()

    except IntegrityError as exc:
        # The unique company_id constraint is the final guard against two
        # concurrent creates. Never expose SQL or driver details to the client.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A database connection for this company already exists or was "
                "changed by another request. Reload the page and try again."
            )
        ) from exc

    db.refresh(connection)

    # The connection (and any snapshot removal above) is committed. Now
    # maintain the derived per-connection JSON file: create it for a new
    # connection, reset it when the target database changed, otherwise
    # create it if this pre-existing connection has no file yet. File
    # failures are logged by the storage service and never fail the save.
    if created_connection:
        write_initial_schema_file(connection)
    elif target_changed:
        reset_schema_file(connection)
    else:
        ensure_initial_schema_file(connection)

    return _to_response(connection)


@router.delete("", response_model=MessageResponse)
def delete_database_connection(
    company: Company = Depends(get_owned_company),
    db: Session = Depends(get_db)
):
    connection = _get_connection(db, company)

    if connection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No database is connected to this company"
        )

    connection_id = connection.id

    db.delete(connection)
    db.commit()

    # The deletion is committed (the JSONB snapshot cascaded with it);
    # only now remove the derived JSON file for this connection.
    delete_schema_file(connection_id)

    return MessageResponse(message="Database connection removed")


@router.post(
    "/schema/introspect",
    response_model=SchemaIntrospectionResponse
)
def introspect_database_schema(
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Inspect the customer database without storing the result."""
    rate_limit_key("db-schema", str(current_user.id), 20, 60)

    connection = _get_connection(db, company)

    if connection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No database is connected to this company"
        )

    try:
        metadata, fingerprint = introspect_connection(connection)

    except (CustomerDatabaseConnectionError, SchemaIntrospectionError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc)
        ) from exc

    return SchemaIntrospectionResponse(
        connection_id=str(connection.id),
        company_id=str(connection.company_id),
        fingerprint=fingerprint,
        summary=summarize_schema(metadata),
        **schema_document(metadata)
    )


@router.post(
    "/schema/refresh",
    response_model=SchemaRefreshResponse
)
def refresh_database_schema(
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Inspect and safely replace the stored schema snapshot."""
    rate_limit_key("db-schema", str(current_user.id), 20, 60)

    connection = _get_connection(db, company)

    if connection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No database is connected to this company"
        )

    try:
        result = refresh_schema(db, connection)

    except (CustomerDatabaseConnectionError, SchemaIntrospectionError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc)
        ) from exc

    except SchemaRefreshError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc)
        ) from exc

    snapshot = result.snapshot

    return SchemaRefreshResponse(
        connection_id=str(snapshot.connection_id),
        company_id=str(snapshot.company_id),
        status=result.status,
        fingerprint=snapshot.fingerprint,
        previous_fingerprint=result.previous_fingerprint,
        schema_version=snapshot.schema_version,
        last_introspected_at=snapshot.last_introspected_at,
        summary=result.summary,
        changes=result.changes
    )


@router.get(
    "/schema",
    response_model=SchemaMetadataResponse
)
def get_database_schema(
    company: Company = Depends(get_owned_company),
    db: Session = Depends(get_db)
):
    """Return the last stored schema metadata for the company's connection."""
    connection = _get_connection(db, company)

    if connection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No database is connected to this company"
        )

    snapshot = get_schema_snapshot(db, connection.id)

    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No schema metadata has been discovered for this database"
        )

    metadata = snapshot.metadata_json

    return SchemaMetadataResponse(
        connection_id=str(snapshot.connection_id),
        company_id=str(snapshot.company_id),
        fingerprint=snapshot.fingerprint,
        schema_version=snapshot.schema_version,
        last_introspected_at=snapshot.last_introspected_at,
        summary=summarize_schema(metadata),
        **schema_document(metadata)
    )


@router.get(
    "/schema/summary",
    response_model=SchemaStoredSummaryResponse
)
def get_database_schema_summary(
    company: Company = Depends(get_owned_company),
    db: Session = Depends(get_db)
):
    """Return counts and freshness for the stored schema metadata."""
    connection = _get_connection(db, company)

    if connection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No database is connected to this company"
        )

    snapshot = get_schema_snapshot(db, connection.id)

    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No schema metadata has been discovered for this database"
        )

    return SchemaStoredSummaryResponse(
        connection_id=str(snapshot.connection_id),
        company_id=str(snapshot.company_id),
        fingerprint=snapshot.fingerprint,
        schema_version=snapshot.schema_version,
        last_introspected_at=snapshot.last_introspected_at,
        summary=summarize_schema(snapshot.metadata_json)
    )
