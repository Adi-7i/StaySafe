"""Environment-backed application settings using Pydantic Settings."""

from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

_ALLOWED_PG_DRIVERS = frozenset({"postgresql", "postgresql+psycopg"})
_ALLOWED_SSLMODES = frozenset({"disable", "allow", "prefer", "require", "verify-ca", "verify-full"})
_SECURE_SSLMODES = frozenset({"require", "verify-ca", "verify-full"})
_CURRENCY_LEN = 3


def _split_csv(raw: str) -> list[str]:
    if not raw.strip():
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def _parse_pg_url_safely(raw_url: str, field_name: str) -> tuple[str, str | None, str | None]:
    """Validate a PostgreSQL URL without ever echoing credentials in errors.

    Returns ``(drivername, database_name, sslmode_query_value)``.
    """
    try:
        parsed = make_url(raw_url)
    except ArgumentError as exc:
        raise ValueError(f"{field_name} is not a valid SQLAlchemy database URL.") from exc

    if parsed.drivername not in _ALLOWED_PG_DRIVERS:
        raise ValueError(
            f"{field_name} must use PostgreSQL with synchronous psycopg 3 "
            "(scheme 'postgresql+psycopg://' or 'postgresql://')."
        )
    if not parsed.host:
        raise ValueError(f"{field_name} must specify a PostgreSQL host.")
    sslmode: str | None = None
    if parsed.query:
        raw_ssl = parsed.query.get("sslmode")
        if isinstance(raw_ssl, str):
            sslmode = raw_ssl.lower()
        elif isinstance(raw_ssl, tuple) and raw_ssl:
            sslmode = raw_ssl[0].lower()
    if sslmode is None and "?" in raw_url:
        query_part = raw_url.split("?", 1)[1]
        qs = parse_qs(query_part)
        if qs.get("sslmode"):
            sslmode = qs["sslmode"][0].lower()
    if sslmode is not None and sslmode not in _ALLOWED_SSLMODES:
        raise ValueError(f"{field_name} specifies an unsupported sslmode.")
    return parsed.drivername, parsed.database, sslmode


def normalize_psycopg_url(raw_url: str) -> str:
    """Normalize plain ``postgresql://`` URLs to synchronous ``postgresql+psycopg://``."""
    parsed = make_url(raw_url)
    if parsed.drivername == "postgresql":
        return parsed.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)
    return raw_url


class Settings(BaseSettings):
    """Typed runtime configuration loaded from environment variables and ``.env``.

    Database URLs are optional at import/startup so liveness probes and unit
    tests work before remote PostgreSQL credentials are configured. Secrets use
    ``SecretStr`` so they never appear in ``repr()`` or validation errors.
    """

    model_config = SettingsConfigDict(
        env_prefix="STAYEASY_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    env: Literal["development", "staging", "production", "test"] = "development"
    debug: bool = False
    app_name: str = "StayEasy API"
    api_v1_prefix: str = "/api/v1"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_json: bool = True

    # OpenAPI / Swagger UI exposure. When None, enabled in non-production only.
    docs_enabled: bool | None = None

    # Security: explicit hosts, CORS, and reverse-proxy header trust.
    allowed_hosts: str = ""
    cors_origins: str = ""
    cors_allow_credentials: bool = True
    trust_proxy_headers: bool = False
    trusted_proxy_ips: str = ""

    # Distinct least-privilege PostgreSQL URLs (kept secret; never logged).
    database_bootstrap_url: SecretStr | None = None
    database_url: SecretStr | None = None
    database_migration_url: SecretStr | None = None
    test_database_url: SecretStr | None = None
    test_database_migration_url: SecretStr | None = None

    # Connection pool & timeout controls tuned conservatively for a single hotel.
    db_echo: bool = False
    db_sslmode: (
        Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"] | None
    ) = None
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_pool_timeout: int = Field(default=10, ge=1, le=120)
    db_pool_recycle: int = Field(default=1800, ge=60, le=86400)
    db_connect_timeout: int = Field(default=5, ge=1, le=60)
    db_statement_timeout_ms: int = Field(default=3000, ge=250, le=60000)

    # Dedicated database names (enforced by bootstrap & test identity guards).
    dev_database_name: str = "stayeasy"
    test_database_name: str = "stayeasy_test"

    # Provisional policy settings pending business confirmation.
    hotel_timezone: str = "UTC"
    default_currency: str = "INR"
    session_ttl_minutes: int = Field(default=480, ge=5, le=43200)
    allow_multi_room_bookings: bool = False
    allow_checkout_with_balance: bool = False

    # Phase 04 Authentication & Security Configuration (provisional defaults).
    argon2_time_cost: int = Field(default=3, ge=1, le=20)
    argon2_memory_cost_kib: int = Field(default=65536, ge=8192, le=1048576)
    argon2_parallelism: int = Field(default=4, ge=1, le=16)
    password_min_length: int = Field(default=12, ge=8, le=64)
    password_max_length: int = Field(default=256, ge=32, le=1024)
    login_max_attempts: int = Field(default=5, ge=1, le=100)
    login_window_minutes: int = Field(default=15, ge=1, le=1440)
    login_throttle_minutes: int = Field(default=15, ge=1, le=1440)

    # Optional CLI-only initial administrator bootstrap inputs (never hardcoded).
    bootstrap_admin_email: str | None = None
    bootstrap_admin_name: str | None = None
    bootstrap_admin_password: SecretStr | None = None

    @field_validator("hotel_timezone")
    @classmethod
    def validate_hotel_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: {value!r}") from exc
        return value

    @field_validator("default_currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) != _CURRENCY_LEN or not cleaned.isalpha() or not cleaned.isascii():
            raise ValueError("default_currency must be a 3-letter ISO 4217 code.")
        return cleaned

    @field_validator("api_v1_prefix")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith("/"):
            raise ValueError("api_v1_prefix must start with '/'")
        return cleaned

    @field_validator(
        "database_bootstrap_url",
        "database_url",
        "database_migration_url",
        "test_database_url",
        "test_database_migration_url",
    )
    @classmethod
    def validate_db_url_field(cls, value: SecretStr | None, info: object) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if not raw:
            return None
        field_name = getattr(info, "field_name", "database_url")
        _parse_pg_url_safely(raw, str(field_name))
        return value

    @model_validator(mode="after")
    def validate_security_and_db_separation(self) -> "Settings":
        origins = self.cors_origins_list
        if self.cors_allow_credentials and "*" in origins:
            raise ValueError(
                "Wildcard CORS origin '*' cannot be combined with cors_allow_credentials=true."
            )

        if self.trust_proxy_headers and not self.trusted_proxy_ips_list:
            raise ValueError(
                "trusted_proxy_ips must be explicitly configured when trust_proxy_headers=true."
            )

        if self.dev_database_name == self.test_database_name:
            raise ValueError("dev_database_name and test_database_name must be distinct.")

        # Guard against accidentally pointing test URLs at the development database.
        dev_db_name: str | None = None
        if self.database_url_value:
            _, dev_db_name, _ = _parse_pg_url_safely(self.database_url_value, "database_url")
        for field_name, test_val in (
            ("test_database_url", self.test_database_url_value),
            ("test_database_migration_url", self.test_database_migration_url_value),
        ):
            if test_val:
                _, test_db, _ = _parse_pg_url_safely(test_val, field_name)
                if dev_db_name and test_db == dev_db_name:
                    raise ValueError(
                        f"{field_name} must not target the same database as database_url."
                    )

        if self.env == "production":
            if self.debug:
                raise ValueError("debug must be false in production.")
            if self.db_echo:
                raise ValueError("db_echo must be false in production to avoid leaking SQL values.")
            hosts = self.allowed_hosts_list
            if not hosts or "*" in hosts:
                raise ValueError(
                    "allowed_hosts must list explicit hostnames (no wildcard) in production."
                )
            if self.database_bootstrap_url_value is not None:
                raise ValueError(
                    "database_bootstrap_url must not be set in the production runtime environment."
                )
            if self.database_url_value:
                _, _, url_ssl = _parse_pg_url_safely(self.database_url_value, "database_url")
                effective_ssl = url_ssl or self.db_sslmode
                if effective_ssl not in _SECURE_SSLMODES:
                    raise ValueError(
                        "Production database_url must enforce TLS "
                        "(sslmode=require, verify-ca, or verify-full)."
                    )
        return self

    def _secret_value(self, secret: SecretStr | None) -> str | None:
        if secret is None:
            return None
        val = secret.get_secret_value().strip()
        return val if val else None

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def effective_docs_enabled(self) -> bool:
        if self.docs_enabled is not None:
            return self.docs_enabled
        return not self.is_production

    @property
    def database_bootstrap_url_value(self) -> str | None:
        return self._secret_value(self.database_bootstrap_url)

    @property
    def database_url_value(self) -> str | None:
        return self._secret_value(self.database_url)

    @property
    def database_migration_url_value(self) -> str | None:
        return self._secret_value(self.database_migration_url)

    @property
    def test_database_url_value(self) -> str | None:
        return self._secret_value(self.test_database_url)

    @property
    def test_database_migration_url_value(self) -> str | None:
        return self._secret_value(self.test_database_migration_url)

    @property
    def has_database_url(self) -> bool:
        return self.database_url_value is not None

    @property
    def bootstrap_admin_password_value(self) -> str | None:
        return self._secret_value(self.bootstrap_admin_password)

    @property
    def all_secret_values(self) -> list[str]:
        """All configured secrets (DB URLs + bootstrap admin password) for log redaction."""
        values = list(self.all_secret_database_urls)
        if self.bootstrap_admin_password_value:
            values.append(self.bootstrap_admin_password_value)
        return values

    @property
    def all_secret_database_urls(self) -> list[str]:
        """All configured database URLs for proactive log redaction."""
        candidates = (
            self.database_bootstrap_url_value,
            self.database_url_value,
            self.database_migration_url_value,
            self.test_database_url_value,
            self.test_database_migration_url_value,
        )
        return [c for c in candidates if c is not None]

    @property
    def cors_origins_list(self) -> list[str]:
        return _split_csv(self.cors_origins)

    @property
    def allowed_hosts_list(self) -> list[str]:
        return _split_csv(self.allowed_hosts)

    @property
    def trusted_proxy_ips_list(self) -> list[str]:
        return _split_csv(self.trusted_proxy_ips)

    @property
    def hotel_zoneinfo(self) -> ZoneInfo:
        return ZoneInfo(self.hotel_timezone)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
