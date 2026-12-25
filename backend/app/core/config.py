from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    # ------------------------------------------------------------------
    # Application
    # ------------------------------------------------------------------
    APP_NAME: str = "QueryAgent"
    APP_ENV: str = "development"  # development | production

    # QueryAgent's own application database (NOT a customer database)
    DATABASE_URL: str

    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REMEMBER_ME_EXPIRE_DAYS: int = 7

    # ------------------------------------------------------------------
    # Frontend / CORS / cookies
    # ------------------------------------------------------------------
    # Comma separated list of browser origins allowed to call the API.
    FRONTEND_ORIGINS: str = (
        "http://localhost:8080,http://127.0.0.1:8080,"
        "http://localhost:5500,http://127.0.0.1:5500"
    )
    # None = automatic (secure cookie only when APP_ENV=production)
    COOKIE_SECURE: bool | None = None
    COOKIE_SAMESITE: str = "lax"  # lax | strict | none
    COOKIE_DOMAIN: str | None = None

    # Trust X-Forwarded-For for rate limiting (only behind a trusted proxy)
    TRUST_PROXY_HEADERS: bool = False
    RATE_LIMIT_ENABLED: bool = True

    # ------------------------------------------------------------------
    # Forgot password (OTP)
    # ------------------------------------------------------------------
    OTP_LENGTH: int = 6
    OTP_EXPIRE_MINUTES: int = 10
    OTP_MAX_ATTEMPTS: int = 5
    OTP_RESEND_COOLDOWN_SECONDS: int = 60
    OTP_MAX_REQUESTS_PER_HOUR: int = 5
    RESET_TOKEN_EXPIRE_MINUTES: int = 10

    # ------------------------------------------------------------------
    # Email delivery for OTP codes
    # ------------------------------------------------------------------
    # auto    = SMTP when SMTP_HOST is set, otherwise "console" (development only)
    # smtp    = always SMTP
    # console = print the email to the server console (development only)
    EMAIL_BACKEND: str = "auto"
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM_EMAIL: str | None = None
    SMTP_FROM_NAME: str = "QueryAgent"
    SMTP_USE_TLS: bool = True   # STARTTLS (port 587)
    SMTP_USE_SSL: bool = False  # implicit TLS (port 465)
    SMTP_TIMEOUT_SECONDS: int = 15

    # ------------------------------------------------------------------
    # Customer PostgreSQL connections
    # ------------------------------------------------------------------
    # One or more Fernet keys, comma separated (first key encrypts, all decrypt).
    # Generate with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    ENCRYPTION_KEY: str | None = None

    # SSRF protection is always enforced for customer database hosts.
    # This allowlist is the only way to permit private/loopback/reserved hosts.
    # Comma separated exact hostnames, IP addresses, or CIDR ranges.
    DB_HOST_ALLOWLIST: str = ""

    DB_CONNECT_TIMEOUT_SECONDS: int = Field(default=8, ge=1, le=60)
    # Used for TCP user timeout and PostgreSQL statement_timeout.
    DB_READ_TIMEOUT_SECONDS: int = Field(default=8, ge=1, le=60)

    # Schema discovery is metadata-only. Empty allowlist = all non-system
    # schemas. Limits prevent unbounded metadata queries.
    DB_SCHEMA_ALLOWLIST: str = ""
    DB_SCHEMA_MAX_TABLES: int = Field(default=1000, ge=1, le=5000)
    DB_SCHEMA_MAX_COLUMNS: int = Field(default=20000, ge=1, le=100000)
    DB_SCHEMA_TIMEOUT_SECONDS: int = Field(default=30, ge=1, le=120)

    # Directory for derived per-connection schema JSON files (one file per
    # customer database connection). Empty/unset = backend/schema_storage/.
    # The PostgreSQL JSONB snapshot remains the source of truth; these files
    # are regenerable copies written only after the database commits.
    SCHEMA_FILE_STORAGE_DIR: str | None = None

    # Chat conversations: how much recent history is prepared as LLM context
    # and when older messages become eligible for summarization. Raw
    # messages are always retained in PostgreSQL; these limits only bound
    # what is sent as context and the size of the stored summary.
    CHAT_CONTEXT_MAX_MESSAGES: int = Field(default=20, ge=1, le=100)
    CHAT_CONTEXT_MAX_CHARS: int = Field(default=24000, ge=1000, le=100000)
    CHAT_SUMMARY_TRIGGER_MESSAGES: int = Field(default=20, ge=1, le=500)
    CHAT_SUMMARY_MAX_CHARS: int = Field(default=4000, ge=500, le=12000)
    # Per-authenticated-user chat message budget (in-memory sliding window).
    CHAT_MESSAGE_RATE_LIMIT: int = Field(default=20, ge=1, le=1000)
    CHAT_MESSAGE_RATE_WINDOW_SECONDS: int = Field(default=60, ge=1, le=86400)
    # Local LLM capacity protection (one shared in-process gate).
    LOCAL_LLM_MAX_CONCURRENCY: int = Field(default=1, ge=1, le=32)
    LOCAL_LLM_INFERENCE_ACQUIRE_TIMEOUT_SECONDS: float = Field(
        default=2.0, gt=0, le=60
    )
    # Maximum page sizes for conversation/message list endpoints.
    CHAT_LIST_MAX_LIMIT: int = Field(default=100, ge=1, le=100)
    CHAT_MESSAGE_MAX_LIMIT: int = Field(default=200, ge=1, le=200)

    # Insecure SSL modes (disable/allow/prefer) are always refused in
    # production. In development they require this explicit opt-in.
    DB_ALLOW_INSECURE_SSL: bool = False
    # Optional CA bundle passed to libpq as sslrootcert for verify-ca/verify-full.
    DB_SSL_CA_CERT: str | None = None

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # ------------------------------------------------------------------
    # Derived values
    # ------------------------------------------------------------------
    @property
    def is_production(self) -> bool:
        return self.APP_ENV.strip().lower() == "production"

    @property
    def cors_origins(self) -> list[str]:
        return [
            origin.strip().rstrip("/")
            for origin in self.FRONTEND_ORIGINS.split(",")
            if origin.strip()
        ]

    @property
    def cookie_secure(self) -> bool:
        if self.COOKIE_SECURE is not None:
            return self.COOKIE_SECURE
        return self.is_production

    @property
    def cookie_samesite(self) -> str:
        return self.COOKIE_SAMESITE.strip().lower()

    @property
    def smtp_configured(self) -> bool:
        return bool(self.SMTP_HOST and self.SMTP_FROM_EMAIL)

    @property
    def schema_storage_dir(self) -> Path:
        raw = (self.SCHEMA_FILE_STORAGE_DIR or "").strip()
        if not raw:
            return BASE_DIR / "schema_storage"
        configured = Path(raw).expanduser()
        return configured if configured.is_absolute() else BASE_DIR / configured

    @model_validator(mode="after")
    def _validate_security_settings(self) -> "Settings":
        if self.cookie_samesite not in {"lax", "strict", "none"}:
            raise ValueError("COOKIE_SAMESITE must be lax, strict or none")

        if self.cookie_samesite == "none" and not self.cookie_secure:
            raise ValueError(
                "COOKIE_SAMESITE=none requires COOKIE_SECURE=true (HTTPS)"
            )

        if self.EMAIL_BACKEND.strip().lower() not in {"auto", "smtp", "console"}:
            raise ValueError("EMAIL_BACKEND must be auto, smtp or console")

        if not 4 <= self.OTP_LENGTH <= 10:
            raise ValueError("OTP_LENGTH must be between 4 and 10")

        if self.is_production and len(self.SECRET_KEY) < 32:
            raise ValueError(
                "SECRET_KEY must be at least 32 characters in production"
            )

        return self


settings = Settings()
