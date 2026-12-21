"""المستندات: قاموس الأنواع، ومتطلبات كل تصنيف، ومستندات الشركة وإصداراتها (الإصدار لا يُعدَّل ولا يُحذف)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (JSON, BigInteger, Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UTCDateTime, UUIDPk

VERIFICATION_STATUSES = ("pending", "verified", "rejected")
SCAN_STATUSES = ("clean", "skipped")  # المصاب لا يُخزَّن أصلاً


class DocumentType(UUIDPk, Timestamps, Base):
    __tablename__ = "document_types"
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name_ar: Mapped[str] = mapped_column(String(200), unique=True)
    description_ar: Mapped[str | None] = mapped_column(String(500))
    has_expiry: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    has_number: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    allowed_mime: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["application/pdf"])
    max_size_mb: Mapped[int | None] = mapped_column(Integer)  # فارغ = الإعداد العام uploads.max_size_mb
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    sort_order: Mapped[int] = mapped_column(Integer, default=100, server_default="100")
    # suggested: مقترح أولي بانتظار اعتماد الإدارة | admin: أضافته الإدارة
    origin: Mapped[str] = mapped_column(String(16), default="admin", server_default="admin")


class CategoryDocumentRequirement(Base):
    __tablename__ = "category_document_requirements"
    category_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True)
    document_type_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("document_types.id", ondelete="RESTRICT"),
                                                        primary_key=True)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    document_type: Mapped[DocumentType] = relationship(lazy="joined")


class CompanyDocument(UUIDPk, Timestamps, Base):
    __tablename__ = "company_documents"
    __table_args__ = (
        # مستند واحد نشط لكل نوع؛ التجديد إصدار جديد من المستند نفسه
        Index("uq_company_documents_type_active", "company_id", "document_type_id", unique=True,
              sqlite_where=text("deleted_at IS NULL"), postgresql_where=text("deleted_at IS NULL")),
        Index("ix_company_documents_expiry", "expiry_date"),
        CheckConstraint("verification_status IN ('pending','verified','rejected')", name="verification_status"),
        CheckConstraint("issue_date IS NULL OR expiry_date IS NULL OR issue_date <= expiry_date", name="dates_order"),
    )
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"), index=True)
    document_type_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("document_types.id", ondelete="RESTRICT"))
    doc_no: Mapped[str | None] = mapped_column(String(100))
    issuer: Mapped[str | None] = mapped_column(String(200))
    issue_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    verification_status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    rejection_reason: Mapped[str | None] = mapped_column(String(1000))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    delete_reason: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    document_type: Mapped[DocumentType] = relationship(lazy="joined")
    versions: Mapped[list[DocumentVersion]] = relationship(back_populates="document", order_by="DocumentVersion.version_no",
                                                           lazy="selectin")
    __mapper_args__ = {"version_id_col": version}

    @property
    def current_version(self) -> DocumentVersion | None:
        return self.versions[-1] if self.versions else None


class DocumentVersion(UUIDPk, Base):
    """ملف مرفوع. للإضافة فقط: محمي بـ trigger في قاعدة البيانات من التعديل والحذف."""
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version_no"),
        CheckConstraint("scan_status IN ('clean','skipped')", name="scan_status"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
    )
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("company_documents.id", ondelete="RESTRICT"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    storage_key: Mapped[str] = mapped_column(String(200), unique=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    mime: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    scan_status: Mapped[str] = mapped_column(String(16))
    scan_detail: Mapped[str | None] = mapped_column(String(300))
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    uploaded_at: Mapped[datetime] = mapped_column(UTCDateTime)
    document: Mapped[CompanyDocument] = relationship(back_populates="versions")



