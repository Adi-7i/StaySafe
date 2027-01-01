"""Serve the real API on loopback with a run-owned PostgreSQL test schema."""

import getpass
import secrets
import sys
from collections.abc import Awaitable, Callable

import uvicorn
from fastapi import Request, Response
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker
from starlette.responses import JSONResponse
from tests.postgres_schema import APP_DATABASE_URL, MIGRATION_DATABASE_URL, isolated_postgres

from stayeasy.core.config import Settings
from stayeasy.core.database import DatabaseManager
from stayeasy.main import create_app
from stayeasy.modules.accounts.bootstrap import bootstrap_initial_admin

HOST = "127.0.0.1"
PORT = 8011
FIXTURE_HEADER = "X-StayEasy-Fixture"
ADMIN_EMAIL = "postman-fixture-admin@example.invalid"


class FixtureDatabaseManager(DatabaseManager):
    def __init__(self, settings: Settings, engine: Engine) -> None:
        super().__init__(settings)
        self.fixture_engine = engine
        self.fixture_sessions = sessionmaker(engine, autoflush=False, expire_on_commit=False)

    @property
    def is_configured(self) -> bool:
        return True

    def get_engine(self) -> Engine:
        return self.fixture_engine

    def get_session_factory(self) -> sessionmaker[Session]:
        return self.fixture_sessions


def serve_fixture(password: str, *, port: int = PORT) -> None:
    if not APP_DATABASE_URL:
        raise SystemExit("Configure the existing development database in .env first.")
    fixture_id = secrets.token_hex(16)
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=None,
        database_migration_url=None,
        hotel_timezone="Asia/Kolkata",
        allowed_hosts=HOST,
        api_v1_prefix="/api/v1",
        docs_enabled=True,
    )
    with isolated_postgres(APP_DATABASE_URL, migration_url=MIGRATION_DATABASE_URL) as fixture:
        manager = FixtureDatabaseManager(settings, fixture.runtime)
        with manager.get_session_factory()() as session:
            bootstrap_initial_admin(
                session,
                email=ADMIN_EMAIL,
                full_name="Postman Fixture Administrator",
                password=password,
                settings=settings,
            )
        app = create_app(settings, database_manager=manager)

        @app.middleware("http")
        async def require_fixture_header(
            request: Request, call_next: Callable[[Request], Awaitable[Response]]
        ) -> Response:
            proof = request.headers.get(FIXTURE_HEADER, "")
            discovery = request.method == "GET" and request.url.path == "/api/v1/health/live"
            if not discovery and not secrets.compare_digest(proof.encode(), fixture_id.encode()):
                return JSONResponse({"error": "Fixture identifier required."}, status_code=403)
            response: Response = await call_next(request)
            response.headers[FIXTURE_HEADER] = fixture_id
            return response

        sys.stdout.write(
            f"base_url=http://{HOST}:{port}\nfixture_id={fixture_id}\nadmin_username={ADMIN_EMAIL}\n"
        )
        sys.stdout.flush()
        uvicorn.run(app, host=HOST, port=port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    serve_fixture(getpass.getpass("Choose a password for the synthetic fixture administrator: "))
