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


def normalize_staff_email(value: str) -> str:
    email = _normalize_email(value)
    local, _, domain = email.partition("@")
    if (
        not local
        or "@" in domain
        or any(not part for part in domain.split("."))
        or any(char.isspace() or not char.isprintable() for char in email)
    ):
        raise ValueError("Invalid email address format.")
    return email


def normalize_staff_name(value: str) -> str:
    name = value.strip()
    if len(name) < 2 or not name.isprintable():
        raise ValueError("Enter a valid staff name.")
    return name


class AccountMutation(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(
        min_length=1, max_length=256, repr=False, json_schema_extra={"writeOnly": True}
    )

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return _normalize_email(value)


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_at: datetime
    user: "StaffUserResponse"


class ChangePasswordRequest(AccountMutation):
    current_password: str = Field(
        min_length=1, max_length=256, repr=False, json_schema_extra={"writeOnly": True}
    )
    new_password: str = Field(
        min_length=1, max_length=256, repr=False, json_schema_extra={"writeOnly": True}
    )


class PasswordResetRequest(AccountMutation):
    new_password: str = Field(
        min_length=1, max_length=256, repr=False, json_schema_extra={"writeOnly": True}
    )


class SessionsRevokedResponse(BaseModel):
    sessions_revoked: int = Field(ge=0)


class StaffUserCreate(AccountMutation):
    email: str = Field(max_length=255)
    full_name: str = Field(min_length=2, max_length=150)
    password: str = Field(
        min_length=1, max_length=256, repr=False, json_schema_extra={"writeOnly": True}
    )
    role: StaffRole = StaffRole.RECEPTIONIST
    roles: list[StaffRole] | None = Field(default=None, min_length=1, max_length=3)

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return normalize_staff_email(value)

    @field_validator("full_name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return normalize_staff_name(value)


class StaffUserUpdate(AccountMutation):
    full_name: str = Field(min_length=2, max_length=150)

    @field_validator("full_name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return normalize_staff_name(value)


class AssignRolesRequest(AccountMutation):
    roles: list[StaffRole] = Field(min_length=1, max_length=3)


class RolePermissionsUpdateRequest(AccountMutation):
    permissions: list[Permission]


class PermissionOverrideRequest(AccountMutation):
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


class StaffAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: StaffRole
    roles: list[StaffRole] = Field(default_factory=list)
    is_active: bool
    created_at: datetime
    updated_at: datetime


class StaffUserResponse(StaffAccountResponse):
    last_login_at: datetime | None
    password_changed_at: datetime | None = None
    deactivated_at: datetime | None = None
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
        return role in self.roles if self.roles else role == self.role
