from __future__ import annotations

import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    username: str
    full_name: str
    email: str
    is_active: bool
    must_change_password: bool
    role_codes: list[str]
    last_login_at: datetime | None
    locked_until: datetime | None
    created_at: datetime


class MeOut(UserOut):
    permissions: list[str]


class UserCreate(BaseModel):
    username: str
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    temporary_password: str = Field(max_length=256)
    roles: list[str] = Field(min_length=1)

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        v = v.strip().lower()
        if not USERNAME_RE.fullmatch(v):
            raise ValueError("اسم المستخدم: 3–64 حرفاً لاتينياً صغيراً أو أرقاماً أو . _ -")
        return v


class UserUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=2, max_length=200)
    email: EmailStr | None = None
    is_active: bool | None = None
    roles: list[str] | None = Field(None, min_length=1)


class ResetPasswordIn(BaseModel):
    temporary_password: str = Field(max_length=256)


class PermissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    code: str
    name_ar: str


class RoleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    code: str
    name_ar: str
    permissions: list[PermissionOut]


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    at: datetime
    actor_id: uuid.UUID | None
    actor_username: str | None
    action: str
    entity_type: str | None
    entity_id: str | None
    outcome: str
    details: dict | None
    ip: str | None
    request_id: str | None
    hash: str


class SettingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    key: str
    value: object | None
    scope: str
    description_ar: str | None
    updated_at: datetime


class SettingIn(BaseModel):
    value: object | None
    reason: str | None = Field(None, max_length=1000)
