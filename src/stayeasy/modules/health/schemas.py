"""Schemas for liveness and readiness endpoints."""

from typing import Literal

from pydantic import BaseModel


class LivenessResponse(BaseModel):
    """Response from /health/live (never requires database connectivity)."""

    status: Literal["ok"]
    service: str
    version: str
    environment: str


class ReadinessResponse(BaseModel):
    """Response from /health/ready reporting database availability separately."""

    status: Literal["ok", "degraded"]
    database: Literal["ok", "unconfigured", "unavailable"]
    detail: str
