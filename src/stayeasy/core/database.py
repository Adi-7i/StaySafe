"""Synchronous SQLAlchemy 2.x metadata, pooling, transactions, and sessions."""

import logging
import uuid
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import datetime
from enum import StrEnum
from typing import Literal

from fastapi import Request
from sqlalchemy import DateTime, Engine, Enum, MetaData, Uuid, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from stayeasy.core.config import Settings, get_settings, normalize_psycopg_url
from stayeasy.core.exceptions import DatabaseUnavailableError
from stayeasy.core.time import utc_now

logger = logging.getLogger(__name__)

# Consistent constraint naming simplifies Alembic autogenerate & migrations.
NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base shared by all StayEasy ORM models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UUIDPrimaryKeyMixin:
    """UUID v4 primary key mixin used consistently across StayEasy models."""

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    """Timezone-aware UTC created/updated timestamp convention."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


def str_enum_type(enum_cls: type[StrEnum], *, name: str, length: int = 24) -> Enum:
    """SQLAlchemy non-native Enum persisting ``StrEnum.value`` (not ``.name``).

    Ensures database values match lowercase API values and PostgreSQL partial
    constraints such as ``WHERE (status IN ('reserved', 'occupied'))``.
    """
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        length=length,
        values_callable=lambda cls: [member.value for member in cls],
    )


def build_postgres_connect_args(
    url: str,
    *,
    connect_timeout: int,
    statement_timeout_ms: int,
    sslmode: str | None = None,
) -> dict[str, object]:
    """Construct safe psycopg 3 connection arguments (timeouts + optional TLS)."""
    args: dict[str, object] = {
        "connect_timeout": connect_timeout,
        "options": f"-c statement_timeout={statement_timeout_ms}",
        # Detect a remote peer or NAT mapping that silently dropped an idle connection.
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 3,
    }
    parsed = make_url(url)
    if sslmode and "sslmode" not in parsed.query:
        args["sslmode"] = sslmode
    if parsed.query.get("sslmode", sslmode) == "verify-full":
        # libpq otherwise prefers GSS encryption when GSSAPI is available.
        args["gssencmode"] = "disable"
    return args


def create_stayeasy_engine(url: str, settings: Settings) -> Engine:
    """Create a pooled synchronous SQLAlchemy engine for PostgreSQL via psycopg 3."""
    normalized = normalize_psycopg_url(url)
    connect_args = build_postgres_connect_args(
        normalized,
        connect_timeout=settings.db_connect_timeout,
        statement_timeout_ms=settings.db_statement_timeout_ms,
        sslmode=settings.db_sslmode,
    )
    return create_engine(
        normalized,
        echo=settings.db_echo,
        hide_parameters=True,  # Prevents secrets/PII from leaking in SQLAlchemy error strings.
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout,
        pool_recycle=settings.db_pool_recycle,
        connect_args=connect_args,
    )


class DatabaseManager:
    """Lazily initializes a synchronous SQLAlchemy Engine and Session factory.

    Does not open network connections on import or during FastAPI startup.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings
        self._engine: Engine | None = None
        self._session_factory: sessionmaker[Session] | None = None

    @property
    def settings(self) -> Settings:
        return self._settings if self._settings is not None else get_settings()

    @property
    def is_configured(self) -> bool:
        return self.settings.has_database_url

    @property
    def has_engine(self) -> bool:
        return self._engine is not None

    def get_engine(self) -> Engine:
        if self._engine is not None:
            return self._engine
        url = self.settings.database_url_value
        if not url:
            raise DatabaseUnavailableError(
                "Database connection is not configured.",
                code="database_not_configured",
            )
        self._engine = create_stayeasy_engine(url, self.settings)
        self._session_factory = sessionmaker(
            bind=self._engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        return self._engine

    def get_session_factory(self) -> sessionmaker[Session]:
        if self._session_factory is None:
            self.get_engine()
        if self._session_factory is None:  # pragma: no cover - defensive guard
            raise DatabaseUnavailableError(
                "Database session factory could not be initialized.",
                code="database_not_configured",
            )
        return self._session_factory

    def dispose(self) -> None:
        if self._engine is not None:
            self._engine.dispose()
            self._engine = None
            self._session_factory = None

    def check_readiness(self) -> tuple[Literal["ok", "unconfigured", "unavailable"], str]:
        """Run a lightweight, bounded connectivity check without exposing credentials."""
        if not self.is_configured:
            return "unconfigured", "Database URL is not configured."
        try:
            engine = self.get_engine()
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return "ok", "Database connection healthy."
        except SQLAlchemyError as exc:
            logger.warning(
                "database_readiness_failed",
                extra={"event": "database_readiness_failed", "error_type": type(exc).__name__},
            )
            return "unavailable", "Unable to reach the configured database."


db_manager = DatabaseManager()


@contextmanager
def unit_of_work(session: Session) -> Iterator[Session]:
    """Explicit atomic transaction boundary for service-layer multi-step writes.

    Commits once on clean exit and rolls back completely on any exception.
    Compatible with SQLAlchemy 2.x autobegin semantics (does not fail when a
    preceding SELECT already opened a transaction on the session).
    """
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise


def get_db_manager(request: Request) -> DatabaseManager:
    manager: DatabaseManager = request.app.state.db_manager
    return manager


def get_db(request: Request) -> Generator[Session]:
    """FastAPI dependency yielding one synchronous SQLAlchemy session per request.

    Services own explicit commit boundaries (directly or via ``unit_of_work``).
    Unhandled exceptions roll back the active transaction before returning the
    connection cleanly to the pool.
    """
    session = get_db_manager(request).get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
