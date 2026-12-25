"""Liveness and database readiness endpoints."""

from fastapi import APIRouter, Depends, Response, status

from stayeasy import __version__
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.database import DatabaseManager, db_manager
from stayeasy.modules.health.schemas import LivenessResponse, ReadinessResponse

router = APIRouter(prefix="/health", tags=["Health"])


def get_db_manager() -> DatabaseManager:
    """Return the active DatabaseManager (overridable in tests)."""
    return db_manager


@router.get("/live", response_model=LivenessResponse, summary="Liveness check")
def liveness(settings: Settings = Depends(get_settings)) -> LivenessResponse:
    """Verify the API process is running. Does not require PostgreSQL."""
    return LivenessResponse(
        status="ok",
        service=settings.app_name,
        version=__version__,
        environment=settings.env,
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness check",
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ReadinessResponse,
            "description": "Database is unconfigured or unreachable.",
        }
    },
)
def readiness(
    response: Response,
    manager: DatabaseManager = Depends(get_db_manager),
) -> ReadinessResponse:
    """Check whether the configured PostgreSQL database is reachable."""
    db_state, detail = manager.check_readiness()
    if db_state == "ok":
        return ReadinessResponse(status="ok", database=db_state, detail=detail)
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(status="degraded", database=db_state, detail=detail)
