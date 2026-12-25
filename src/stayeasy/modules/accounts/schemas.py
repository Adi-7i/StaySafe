"""Pydantic schemas for authentication, staff management, and RBAC."""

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


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class PasswordResetRequest(BaseModel):
    new_password: str = Field(min_length=1, max_length=256)


class SessionsRevokedResponse(BaseModel):
    sessions_revoked: int = Field(ge=0)


class StaffUserCreate(BaseModel):
    email: str = Field(max_length=255)
    full_name: str = Field(min_length=2, max_length=150)
    password: str = Field(min_length=1, max_length=256)
    role: StaffRole = StaffRole.RECEPTIONIST
    roles: list[StaffRole] | None = None

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return _normalize_email(value)


class StaffUserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    role: StaffRole | None = None
    is_active: bool | None = None


class AssignRolesRequest(BaseModel):
    roles: list[StaffRole] = Field(min_length=1)


class RolePermissionsUpdateRequest(BaseModel):
    permissions: list[Permission]


class PermissionOverrideRequest(BaseModel):
    permission: Permission
    effect: Literal["allow", "deny"]


class PermissionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    resource: str
    action: str
    description: str | None
    is_implemented: bool


class RoleResponse(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None
    is_system: bool
    permissions: list[str] = Field(default_factory=list)


class StaffUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: StaffRole
    roles: list[StaffRole] = Field(default_factory=list)
    is_active: bool
    last_login_at: datetime | None
    password_changed_at: datetime | None = None
    deactivated_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    effective_permissions: list[Permission] = Field(default_factory=list)


class AuthenticatedActor(BaseModel):
    """Lightweight live-loaded representation of the authenticated staff member."""

    user_id: uuid.UUID
    email: str
    full_name: str
    role: StaffRole
    roles: frozenset[StaffRole] = Field(default_factory=frozenset)
    permissions: frozenset[Permission]
    session_id: uuid.UUID

    def has_permission(self, permission: Permission) -> bool:
        return permission in self.permissions

    def has_role(self, role: StaffRole) -> bool:
        return role in self.roles or role == self.role
