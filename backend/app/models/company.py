from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (JSON, Boolean, CheckConstraint, Column, ForeignKey, Index, Integer, String, Table, Text,
                        UniqueConstraint, Uuid, text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UTCDateTime, UUIDPk

COMPANY_STATUSES = ("pending_review", "verified")


class Category(UUIDPk, Timestamps, Base):
    __tablename__ = "categories"
    __table_args__ = (
        Index("uq_categories_name_ar_active", "name_ar", unique=True,
              sqlite_where=text("deleted_at IS NULL"), postgresql_where=text("deleted_at IS NULL")),
    )
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name_ar: Mapped[str] = mapped_column(String(200))
    description_ar: Mapped[str | None] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    sort_order: Mapped[int] = mapped_column(Integer, default=100, server_default="100")
    # inventory: ورد في الجرد | prompt: من قائمة المتطلبات | admin: أضافته الإدارة
    origin: Mapped[str] = mapped_column(String(16), default="admin", server_default="admin")
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


company_categories = Table(
    "company_categories", Base.metadata,
    Column("company_id", Uuid, ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True),
    Column("category_id", Uuid, ForeignKey("categories.id", ondelete="RESTRICT"), primary_key=True),
    Index("ix_company_categories_category", "category_id"),
)


class CompanyPhone(UUIDPk, Base):
    __tablename__ = "company_phones"
    company_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    # نص وليس رقماً: يحفظ الصفر في البداية والصيغة كما وردت
    number_raw: Mapped[str] = mapped_column(String(40))
    number_normalized: Mapped[str] = mapped_column(String(20), index=True)
    label: Mapped[str | None] = mapped_column(String(50))
    position: Mapped[int] = mapped_column(Integer, default=0)


class Company(UUIDPk, Timestamps, Base):
    __tablename__ = "companies"
    __table_args__ = (
        Index("uq_companies_file_no", "file_no", unique=True,
              sqlite_where=text("file_no IS NOT NULL AND deleted_at IS NULL"),
              postgresql_where=text("file_no IS NOT NULL AND deleted_at IS NULL")),
        Index("uq_companies_commercial_reg_no", "commercial_reg_no", unique=True,
              sqlite_where=text("commercial_reg_no IS NOT NULL AND deleted_at IS NULL"),
              postgresql_where=text("commercial_reg_no IS NOT NULL AND deleted_at IS NULL")),
        Index("uq_companies_tax_no", "tax_no", unique=True,
              sqlite_where=text("tax_no IS NOT NULL AND deleted_at IS NULL"),
              postgresql_where=text("tax_no IS NOT NULL AND deleted_at IS NULL")),
        Index("ix_companies_status", "record_status", "deleted_at"),
        CheckConstraint("record_status IN ('pending_review', 'verified')", name="record_status"),
    )

    file_no: Mapped[str | None] = mapped_column(String(50))
    legal_name: Mapped[str] = mapped_column(String(300))
    trade_name: Mapped[str | None] = mapped_column(String(300))
    # الاسم حرفياً كما ورد في المصدر (الجرد) — لا يُصحَّح
    name_as_source: Mapped[str | None] = mapped_column(String(300))
    # تطبيع للبحث: الاسم القانوني + التجاري + كما ورد
    search_name: Mapped[str] = mapped_column(String(1000), index=True)
    commercial_reg_no: Mapped[str | None] = mapped_column(String(50))
    tax_no: Mapped[str | None] = mapped_column(String(50))
    legal_form: Mapped[str | None] = mapped_column(String(100))
    # التصنيف الرئيسي (يجب أن يكون ضمن تصنيفات الشركة) — دعم تعدد الأنشطة عبر company_categories
    primary_category_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("categories.id", ondelete="RESTRICT"), index=True)
    activity: Mapped[str | None] = mapped_column(String(500))
    address: Mapped[str | None] = mapped_column(String(500))
    city: Mapped[str | None] = mapped_column(String(100), index=True)
    email: Mapped[str | None] = mapped_column(String(254))
    authorized_person: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    # ملاحظة تاريخية من الجرد («تجديد جميع المستندات»…) — لا تُستنتج منها أي حالة
    historical_note: Mapped[str | None] = mapped_column(Text)

    source_document: Mapped[str | None] = mapped_column(String(300))
    source_page: Mapped[int | None] = mapped_column(Integer)
    source_ref: Mapped[str | None] = mapped_column(String(100))
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    review_reasons: Mapped[list | None] = mapped_column(JSON)

    record_status: Mapped[str] = mapped_column(String(20), default="pending_review", server_default="pending_review")
    verified_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    delete_reason: Mapped[str | None] = mapped_column(String(500))

    # قفل تفاؤلي: يمنع أن يمحو تعديلٌ تعديلاً متزامناً آخر
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    __mapper_args__ = {"version_id_col": version}

    phones: Mapped[list[CompanyPhone]] = relationship(order_by=CompanyPhone.position, cascade="all, delete-orphan",
                                                      lazy="selectin")
    categories: Mapped[list[Category]] = relationship(secondary=company_categories, lazy="selectin",
                                                      order_by=Category.sort_order)


class DuplicateCandidate(UUIDPk, Timestamps, Base):
    """اشتباه تكرار بين شركتين. لا يُدمج شيء آلياً؛ القرار لموظف مخوّل."""
    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        UniqueConstraint("company_a_id", "company_b_id", "reason", name="uq_duplicate_pair_reason"),
        CheckConstraint("company_a_id < company_b_id", name="ordered_pair"),
        CheckConstraint("status IN ('open', 'not_duplicate', 'confirmed_duplicate')", name="status"),
        Index("ix_duplicate_candidates_status", "status"),
    )
    company_a_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("companies.id", ondelete="CASCADE"))
    company_b_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("companies.id", ondelete="CASCADE"))
    # same_name | similar_name | same_phone | same_commercial_reg_no | same_tax_no
    reason: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(24), default="open", server_default="open")
    resolution_note: Mapped[str | None] = mapped_column(String(1000))
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    company_a: Mapped["Company"] = relationship(foreign_keys=[company_a_id], lazy="joined")
    company_b: Mapped["Company"] = relationship(foreign_keys=[company_b_id], lazy="joined")
