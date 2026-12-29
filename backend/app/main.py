import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1.auth import router as auth_router
from app.api.v1.companies import router as companies_router
from app.api.v1.database_connections import router as database_router
from app.api.v1.conversations import (
    router as conversations_router,
    share_router as shared_conversations_router,
)

from app.db.session import engine
from app.core.config import settings
from app.core.crypto import EncryptionNotConfigured, validate_encryption_key
from app.services.email_service import email_delivery_available, resolve_backend

logger = logging.getLogger("queryagent")

def validate_encryption_configuration() -> None:
    """
    Fail startup in production when customer-database encryption is unusable.
    In development the API may still start, but saving a connection returns 503.
    The key itself is never logged or included in the error.
    """
    try:
        validate_encryption_key()

    except EncryptionNotConfigured as exc:
        if settings.is_production:
            raise RuntimeError(
                "ENCRYPTION_KEY is missing or invalid. Configure a valid "
                "Fernet key before starting QueryAgent in production."
            ) from exc

        logger.warning(
            "ENCRYPTION_KEY is missing or invalid: customer database "
            "connections cannot be saved. Set a valid Fernet key in backend/.env."
        )


def log_configuration_warnings() -> None:
    validate_encryption_configuration()

    if settings.is_production and settings.DB_ALLOW_INSECURE_SSL:
        logger.warning(
            "DB_ALLOW_INSECURE_SSL is ignored in production: insecure SSL "
            "modes (disable/allow/prefer) are refused."
        )

    if not email_delivery_available():
        logger.warning(
            "OTP emails cannot be delivered (EMAIL_BACKEND=%s). "
            "Configure SMTP_HOST and SMTP_FROM_EMAIL.",
            resolve_backend()
        )
    elif resolve_backend() == "console":
        logger.warning(
            "EMAIL_BACKEND is 'console': OTP emails are printed here, not sent. "
            "Development only."
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    log_configuration_warnings()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    lifespan=lifespan
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request, exc: RequestValidationError):
    """
    Return the same 422 shape the frontend expects, but never echo the
    submitted input or validation context. This prevents database passwords
    (or other secrets) from appearing in validation-error responses.
    """
    safe_errors = [
        {
            key: value
            for key, value in error.items()
            if key not in {"input", "ctx"}
        }
        for error in exc.errors()
    ]

    return JSONResponse(
        status_code=422,
        content={"detail": jsonable_encoder(safe_errors)}
    )


# Browsers send the login cookie only when the exact frontend origin is allowed
# and the request uses credentials. A wildcard origin is NOT allowed with cookies.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)

app.include_router(auth_router, prefix="/api/v1")

app.include_router(companies_router, prefix="/api/v1")

app.include_router(database_router, prefix="/api/v1")

app.include_router(conversations_router, prefix="/api/v1")

app.include_router(shared_conversations_router, prefix="/api/v1")


@app.get("/")
def home():
    return {
        "message": "Welcome to QueryAgent API",
        "status": "running"
    }


@app.get("/health")
def health_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": "connected"
        }

    except Exception:
        return {
            "status": "unhealthy",
            "database": "disconnected"
        }
