from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.api.schemas_company import CODE_RE, _strip_or_none
from app.services.filecheck import SUPPORTED_MIME


class DocumentTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    code: str
    name_ar: str
    description_ar: str | None
    has_expiry: bool
    has_number: bool
    allowed_mime: list[str]
    max_size_mb: int | None
    is_active: bool
    sort_order: int
    origin: str


def _mimes(v):
    if v is None:
        return v
    v = list(dict.fromkeys(v))
    bad = [m for m in v if m not in SUPPORTED_MIME]
    if bad or not v:
        raise ValueError(f"الأنواع المدعومة فقط: {', '.join(SUPPORTED_MIME)}")
    return v


class DocumentTypeCreate(BaseModel):
    code: str
    name_ar: str = Field(min_length=2, max_length=200)
    description_ar: str | None = Field(None, max_length=500)
    has_expiry: bool = True
    has_number: bool = True
    allowed_mime: list[str] = Field(default_factory=lambda: list(SUPPORTED_MIME))
    max_size_mb: int | None = Field(None, ge=1, le=100)
    sort_order: int = Field(100, ge=0, le=10000)

    _m = field_validator("allowed_mime")(_mimes)

    @field_validator("code")
    @classmethod
    def _code(cls, v):
        v = v.strip().lower()
        if not CODE_RE.fullmatch(v):
            raise ValueError("الرمز: حروف لاتينية صغيرة وأرقام و _ ويبدأ بحرف")
        return v


class DocumentTypeUpdate(BaseModel):
    name_ar: str | None = Field(None, min_length=2, max_length=200)
    description_ar: str | None = Field(None, max_length=500)
    has_expiry: bool | None = None
    has_number: bool | None = None
    allowed_mime: list[str] | None = None
    max_size_mb: int | None = Field(None, ge=1, le=100)
    is_active: bool | None = None
    sort_order: int | None = Field(None, ge=0, le=10000)

    _m = field_validator("allowed_mime")(_mimes)


class RequirementIn(BaseModel):
    document_type_id: uuid.UUID
    is_mandatory: bool = True


class RequirementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    document_type: DocumentTypeOut
    is_mandatory: bool


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    version_no: int
    original_filename: str
    mime: str
    size_bytes: int
    sha256: str
    scan_status: str
    scan_detail: str | None
    uploaded_by: uuid.UUID | None
    uploaded_at: datetime


class DocumentMeta(BaseModel):
    doc_no: str | None = Field(None, max_length=100)
    issuer: str | None = Field(None, max_length=200)
    issue_date: date | None = None
    expiry_date: date | None = None
    notes: str | None = Field(None, max_length=2000)

    _s = field_validator("doc_no", "issuer", "notes", mode="before")(_strip_or_none)

    @model_validator(mode="after")
    def _dates(self):
        if self.issue_date and self.expiry_date and self.issue_date > self.expiry_date:
            raise ValueError("تاريخ الإصدار يجب ألا يكون بعد تاريخ الانتهاء")
        return self


class DocumentUpdate(DocumentMeta):
    version: int = Field(ge=1)


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    company_id: uuid.UUID
    document_type: DocumentTypeOut
    doc_no: str | None
    issuer: str | None
    issue_date: date | None
    expiry_date: date | None
    notes: str | None
    verification_status: str
    rejection_reason: str | None
    verified_by: uuid.UUID | None
    verified_at: datetime | None
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime
    version: int
    versions: list[VersionOut]
    # محسوبة عند القراءة بتوقيت طرابلس
    status: str = ""
    status_ar: str = ""
    days_left: int | None = None
    company_name: str | None = None
    company_file_no: str | None = None


class RequirementStatus(BaseModel):
    document_type: DocumentTypeOut
    is_mandatory: bool
    required_by: list[str]  # أسماء التصنيفات
    document_id: uuid.UUID | None
    status: str
    status_ar: str


class CompanyDocuments(BaseModel):
    documents: list[DocumentOut]
    requirements: list[RequirementStatus]
    missing_mandatory: int
    today: date


class DocumentPage(BaseModel):
    items: list[DocumentOut]
    total: int
    page: int
    page_size: int
    today: date


class VerifyDocIn(BaseModel):
    version: int = Field(ge=1)
    note: str | None = Field(None, max_length=1000)


class RejectDocIn(BaseModel):
    version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=1000)


class DeleteDocIn(BaseModel):
    version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=500)
