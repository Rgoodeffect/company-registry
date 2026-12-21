from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, computed_field, field_validator

from app.core.arabic import is_valid_libyan_phone

CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


def _strip_or_none(v):
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    code: str
    name_ar: str
    description_ar: str | None
    is_active: bool
    sort_order: int
    origin: str


class CategoryWithCount(CategoryOut):
    companies_count: int = 0


class CategoryCreate(BaseModel):
    code: str
    name_ar: str = Field(min_length=2, max_length=200)
    description_ar: str | None = Field(None, max_length=500)
    sort_order: int = Field(100, ge=0, le=10000)

    @field_validator("code")
    @classmethod
    def _code(cls, v):
        v = v.strip().lower()
        if not CODE_RE.fullmatch(v):
            raise ValueError("الرمز: حروف لاتينية صغيرة وأرقام و _ ويبدأ بحرف")
        return v


class CategoryUpdate(BaseModel):
    name_ar: str | None = Field(None, min_length=2, max_length=200)
    description_ar: str | None = Field(None, max_length=500)
    is_active: bool | None = None
    sort_order: int | None = Field(None, ge=0, le=10000)


class PhoneOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    number_raw: str
    number_normalized: str

    @computed_field
    @property
    def is_valid_libyan(self) -> bool:
        return is_valid_libyan_phone(self.number_normalized)


class CompanyBase(BaseModel):
    file_no: str | None = Field(None, max_length=50)
    legal_name: str | None = Field(None, min_length=2, max_length=300)
    trade_name: str | None = Field(None, max_length=300)
    name_as_source: str | None = Field(None, max_length=300)
    commercial_reg_no: str | None = Field(None, max_length=50)
    tax_no: str | None = Field(None, max_length=50)
    legal_form: str | None = Field(None, max_length=100)
    activity: str | None = Field(None, max_length=500)
    address: str | None = Field(None, max_length=500)
    city: str | None = Field(None, max_length=100)
    email: EmailStr | None = None
    authorized_person: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=5000)
    historical_note: str | None = Field(None, max_length=2000)
    source_document: str | None = Field(None, max_length=300)
    source_page: int | None = Field(None, ge=1, le=100000)
    source_ref: str | None = Field(None, max_length=100)
    needs_human_review: bool | None = None
    review_reasons: list[str] | None = Field(None, max_length=50)
    phones: list[str] | None = Field(None, max_length=10)
    category_ids: list[uuid.UUID] | None = Field(None, max_length=20)
    primary_category_id: uuid.UUID | None = None

    _strip = field_validator("file_no", "legal_name", "trade_name", "name_as_source", "commercial_reg_no", "tax_no",
                             "legal_form", "activity", "address", "city", "authorized_person", "notes",
                             "historical_note", "source_document", "source_ref", mode="before")(_strip_or_none)

    @field_validator("phones")
    @classmethod
    def _phones(cls, v):
        if v is None:
            return v
        out = []
        for p in v:
            p = (p or "").strip()
            if not p:
                continue
            if len(p) > 40 or not re.fullmatch(r"[0-9٠-٩+\-.\s()/]+", p):
                raise ValueError(f"رقم هاتف غير صالح: {p}")
            out.append(p)
        return out


class CompanyCreate(CompanyBase):
    legal_name: str = Field(min_length=2, max_length=300)


class CompanyUpdate(CompanyBase):
    version: int = Field(ge=1)


class VersionIn(BaseModel):
    version: int = Field(ge=1)
    note: str | None = Field(None, max_length=1000)


class DeleteIn(BaseModel):
    version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=500)


class CompanySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    file_no: str | None
    legal_name: str
    trade_name: str | None
    city: str | None
    record_status: str
    needs_human_review: bool
    phones: list[PhoneOut]
    categories: list[CategoryOut]
    primary_category_id: uuid.UUID | None
    deleted_at: datetime | None
    updated_at: datetime


class CompanyOut(CompanySummary):
    name_as_source: str | None
    commercial_reg_no: str | None
    tax_no: str | None
    legal_form: str | None
    activity: str | None
    address: str | None
    email: str | None
    authorized_person: str | None
    notes: str | None
    historical_note: str | None
    source_document: str | None
    source_page: int | None
    source_ref: str | None
    review_reasons: list[str] | None
    verified_by: uuid.UUID | None
    verified_at: datetime | None
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None
    created_at: datetime
    version: int


class DuplicateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    company_a_id: uuid.UUID
    company_b_id: uuid.UUID
    company_a_name: str
    company_b_name: str
    reason: str
    detail: str | None
    status: str
    resolution_note: str | None
    resolved_by: uuid.UUID | None
    resolved_at: datetime | None
    created_at: datetime


class CompanyWrite(BaseModel):
    company: CompanyOut
    duplicate_warnings: list[DuplicateOut]


class CompanyPage(BaseModel):
    items: list[CompanySummary]
    total: int
    page: int
    page_size: int


class ResolveIn(BaseModel):
    status: Literal["not_duplicate", "confirmed_duplicate"]
    note: str = Field(min_length=3, max_length=1000)
