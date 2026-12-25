"""Shared pagination models for list endpoints."""

from pydantic import BaseModel, Field


class PageParams(BaseModel):
    """Query parameters controlling offset-based pagination."""

    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class PageResponse[T](BaseModel):
    """Standard paginated response envelope."""

    items: list[T]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
