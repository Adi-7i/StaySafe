"""FastAPI application factory, lifecycle management, and default ASGI entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

import stayeasy.db_models  # noqa: F401
from stayeasy import __version__
from stayeasy.api.openapi import install_openapi_contract
from stayeasy.api.v1.router import api_v1_router
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.database import DatabaseManager, db_manager
from stayeasy.core.exceptions import register_exception_handlers
from stayeasy.core.logging import configure_logging, register_sensitive_values
from stayeasy.core.middleware import RequestContextMiddleware
from stayeasy.modules.health.router import router as health_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup and shutdown lifecycle hooks.

    Intentionally never opens a database connection or runs migrations during
    startup; disposes lazily created engine resources cleanly on shutdown.
    """
    settings: Settings = app.state.settings
    manager: DatabaseManager = app.state.db_manager
    logger.info(
        "application_started",
        extra={
            "event": "application_started",
            "env": settings.env,
            "version": __version__,
            "docs_enabled": settings.effective_docs_enabled,
            "database_configured": settings.has_database_url,
            "database_engine_initialized": manager.has_engine,
        },
    )
    yield
    manager.dispose()
    logger.info(
        "application_stopped",
        extra={
            "event": "application_stopped",
            "database_engine_initialized": manager.has_engine,
        },
    )


def create_app(
    settings: Settings | None = None,
    *,
    database_manager: DatabaseManager | None = None,
) -> FastAPI:
    """Create and configure the StayEasy FastAPI application."""
    cfg = settings if settings is not None else get_settings()
    if database_manager is not None:
        manager = database_manager
    elif settings is not None:
        manager = DatabaseManager(cfg)
    else:
        manager = db_manager

    configure_logging(level=cfg.log_level, use_json=cfg.log_json)
    register_sensitive_values(cfg.all_secret_values)

    docs_enabled = cfg.effective_docs_enabled
    app = FastAPI(
        title=cfg.app_name,
        version=__version__,
        description=(
            "API-first single-hotel property management backend "
            "developed by Cynerza Systems Private Limited."
        ),
        openapi_url="/openapi.json" if docs_enabled else None,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        lifespan=lifespan,
    )

    if docs_enabled:

        @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
        async def redirect_to_docs(request: Request) -> RedirectResponse:
            return RedirectResponse(request.url_for("swagger_ui_html").path)

    app.state.settings = cfg
    app.state.db_manager = manager

    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: cfg
    if cfg.allowed_hosts_list:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=cfg.allowed_hosts_list)
    if cfg.cors_origins_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.cors_origins_list,
            allow_credentials=cfg.cors_allow_credentials,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    # Added last so it wraps outermost: correlation IDs attach even to middleware responses.
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    # Canonical versioned endpoints live at /api/v1/health/*.
    app.include_router(api_v1_router, prefix=cfg.api_v1_prefix)
    # Preserve root /health/* aliases for backward compatibility and orchestrator probes.
    app.include_router(health_router, include_in_schema=False)
    install_openapi_contract(app, cfg.api_v1_prefix)
    return app


app = create_app()
