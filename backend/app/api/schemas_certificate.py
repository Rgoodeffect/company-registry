from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _strip(v):
    return v.strip() if isinstance(v, str) else v


class IssueIn(BaseModel):
    request_id: uuid.UUID
    version: int = Field(ge=1, description="رقم نسخة الطلب (قفل تفاؤلي)")


class ReasonIn(BaseModel):
    version: int = Field(ge=1, description="رقم نسخة الشهادة (قفل تفاؤلي)")
    reason: str = Field(min_length=10, max_length=2000, description="سبب موثق، مثل رقم القرار أو المراسلة")
    _s = field_validator("reason", mode="before")(_strip)


class CertificateEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    type: str
    type_ar: str = ""
    reason: str | None
    actor_username: str | None
    details: dict | None
    at: datetime


class CertificateSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    serial_no: str
    company_id: uuid.UUID
    request_id: uuid.UUID
    company_name_snapshot: str
    file_no_snapshot: str | None
    issue_date: date
    expiry_date: date
    status: str
    display_status: str = ""
    display_status_ar: str = ""
    days_left: int | None = None
    replaces_id: uuid.UUID | None
    replaced_by_id: uuid.UUID | None
    issued_at: datetime


class CertificateOut(CertificateSummary):
    data_snapshot: dict
    validity_months: int
    issued_by: uuid.UUID
    status_reason: str | None
    status_changed_at: datetime | None
    status_changed_by: uuid.UUID | None
    pdf_sha256: str
    pdf_size_bytes: int
    version: int
    events: list[CertificateEventOut]
    allowed_actions: list[str] = []


class CertificatePage(BaseModel):
    items: list[CertificateSummary]
    total: int
    page: int
    page_size: int


class VerificationOut(BaseModel):
    """أقل قدر من البيانات يكفي للتحقق: لا بيانات اتصال ولا مستندات."""
    serial_no: str
    company_name: str
    issue_date: date
    expiry_date: date
    status: str
    status_ar: str
    replaced_by_serial_no: str | None = None
