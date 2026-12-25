"""Shared pytest fixtures for StayEasy unit and HTTP-layer tests."""

import uuid
from collections.abc import Generator
from typing import Literal

import pytest
from fastapi.testclient import TestClient

from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import get_db
from stayeasy.main import create_app
from stayeasy.modules.accounts.permissions import PROVISIONAL_ROLE_PERMISSIONS, Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor


class DummySession:
    """Minimal stand-in session for HTTP dependency-override tests."""

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


class FakeDatabaseManager:
    """Fake DatabaseManager for testing readiness states without a database."""

    def __init__(
        self,
        state: Literal["ok", "unconfigured", "unavailable"],
        detail: str,
    ) -> None:
        self._state = state
        self._detail = detail

    def check_readiness(self) -> tuple[Literal["ok", "unconfigured", "unavailable"], str]:
        return self._state, self._detail


def make_actor(
    role: StaffRole,
    *,
    extra_permissions: set[Permission] | None = None,
    denied_permissions: set[Permission] | None = None,
) -> AuthenticatedActor:
    perms = set(PROVISIONAL_ROLE_PERMISSIONS[role])
    if extra_permissions:
        perms.update(extra_permissions)
    if denied_permissions:
        perms.difference_update(denied_permissions)
    return AuthenticatedActor(
        user_id=uuid.uuid4(),
        email=f"{role.value}@stayeasy.local",
        full_name=f"Test {role.value.title()}",
        role=role,
        permissions=frozenset(perms),
        session_id=uuid.uuid4(),
    )


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        env="test",
        debug=False,
        log_json=False,
        database_url=None,
        hotel_timezone="Asia/Kolkata",
    )


@pytest.fixture
def client(test_settings: Settings) -> Generator[TestClient]:
    app = create_app(test_settings)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def dummy_db_override() -> Generator[DummySession]:
    session = DummySession()
    yield session


def override_db_dependency() -> Generator[DummySession]:
    yield DummySession()


assert callable(get_db)
