from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.schemas_company import _strip_or_none


class RequestCreate(BaseModel):
    company_id: uuid.UUID
    request_type: Literal["new", "renewal"] = "new"
    notes: str | None = Field(None, max_length=5000)
    _s = field_validator("notes", mode="before")(_strip_or_none)


class RequestUpdate(BaseModel):
    version: int = Field(ge=1)
    notes: str | None = Field(None, max_length=5000)
    _s = field_validator("notes", mode="before")(_strip_or_none)


class ActionIn(BaseModel):
    version: int = Field(ge=1)
    comment: str | None = Field(None, max_length=2000)
    _s = field_validator("comment", mode="before")(_strip_or_none)


class AssignIn(BaseModel):
    version: int = Field(ge=1)
    user_id: uuid.UUID | None


class ChecklistAdd(BaseModel):
    version: int = Field(ge=1)
    label: str = Field(min_length=3, max_length=300)
    is_mandatory: bool = True


class ChecklistUpdate(BaseModel):
    version: int = Field(ge=1)
    is_satisfied: bool
    note: str | None = Field(None, max_length=1000)


class ChecklistItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    document_type_id: uuid.UUID | None
    label: str
    is_mandatory: bool
    origin: str
    is_satisfied: bool
    note: str | None
    checked_by: uuid.UUID | None
    checked_at: datetime | None
    document_id: uuid.UUID | None = None
    document_status: str | None = None
    document_status_ar: str | None = None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    action: str
    duty: str
    from_status: str | None
    to_status: str | None
    actor_id: uuid.UUID | None
    actor_username: str | None
    comment: str | None
    details: dict | None
    at: datetime


class RequestSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    request_no: str
    company_id: uuid.UUID
    company_name: str = ""
    request_type: str
    status: str
    status_ar: str = ""
    assigned_to: uuid.UUID | None
    assigned_to_username: str | None = None
    assigned_to_name: str | None = None
    submitted_at: datetime | None
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime
    version: int


class CertificateRef(BaseModel):
    id: uuid.UUID
    serial_no: str
    status: str
    status_ar: str


class RequestOut(RequestSummary):
    notes: str | None
    decision_note: str | None
    suspended_from: str | None
    created_by: uuid.UUID | None
    checklist: list[ChecklistItemOut]
    events: list[EventOut]
    allowed_actions: list[str] = []
    readiness_problems: list[str] = []
    separation_enforced: bool = True
    certificates: list[CertificateRef] = []


class RequestPage(BaseModel):
    items: list[RequestSummary]
    total: int
    page: int
    page_size: int
