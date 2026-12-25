"""Pydantic schemas for staff accounts, login, and permission overrides."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from stayeasy.core.constants import StaffRole
from stayeasy.modules.accounts.permissions import Permission


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if "@" not in cleaned or "." not in cleaned.split("@", 1)[-1]:
        raise ValueError("Invalid email address format.")
    return cleaned


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return _normalize_email(value)


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_at: datetime
    user: "StaffUserResponse"


class StaffUserCreate(BaseModel):
    email: str = Field(max_length=255)
    full_name: str = Field(min_length=2, max_length=150)
    password: str = Field(min_length=10, max_length=256)
    role: StaffRole = StaffRole.RECEPTIONIST

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return _normalize_email(value)


class StaffUserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    role: StaffRole | None = None
    is_active: bool | None = None


class PermissionOverrideRequest(BaseModel):
    permission: Permission
    effect: Literal["allow", "deny"]


class StaffUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: StaffRole
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime
    effective_permissions: list[Permission] = Field(default_factory=list)


class AuthenticatedActor(BaseModel):
    """Lightweight representation of the authenticated staff member on a request."""

    user_id: uuid.UUID
    email: str
    full_name: str
    role: StaffRole
    permissions: frozenset[Permission]
    session_id: uuid.UUID

    def has_permission(self, permission: Permission) -> bool:
        return permission in self.permissions
