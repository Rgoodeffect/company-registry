"""الشهادات (وثيقة التحليل §2.1).

الشهادة الصادرة لا تُعدَّل أبداً: البيانات الجوهرية وملف PDF وبصمته محمية بـ trigger في قاعدة البيانات.
التغيير الوحيد المسموح هو الحالة: issued → revoked (إلغاء) أو issued → replaced (استبدال بشهادة جديدة)،
مع سبب موثق. «منتهية» ليست حالة مخزنة: تُحسب عند القراءة من تاريخ الانتهاء وتاريخ اليوم بتوقيت طرابلس.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import JSON, CheckConstraint, Date, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UTCDateTime, UUIDPk

CERT_STATUSES = ("issued", "revoked", "replaced")
CERT_EVENT_TYPES = ("issued", "downloaded", "revoked", "replaced", "verified")


class CertificateSequence(Base):
    """عدّاد الأرقام المتسلسلة. year = 0 حين لا تحتوي الصيغة {year} (عدّ متصل لا يبدأ من جديد كل سنة)."""
    __tablename__ = "certificate_sequences"
    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    last_value: Mapped[int] = mapped_column(Integer, default=0)


class Certificate(UUIDPk, Base):
    __tablename__ = "certificates"
    __table_args__ = (
        CheckConstraint("status IN ('issued','revoked','replaced')", name="status"),
        CheckConstraint("expiry_date > issue_date", name="dates"),
        CheckConstraint("status <> 'revoked' OR (status_changed_at IS NOT NULL AND status_reason IS NOT NULL)",
                        name="revoked_fields"),
        CheckConstraint("status <> 'replaced' OR (replaced_by_id IS NOT NULL AND status_reason IS NOT NULL)",
                        name="replaced_fields"),
        Index("ix_certificates_company_status", "company_id", "status"),
        Index("ix_certificates_expiry", "expiry_date"),
    )
    serial_no: Mapped[str] = mapped_column(String(64), unique=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"), index=True)
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("registration_requests.id", ondelete="RESTRICT"),
                                                  index=True)
    # لقطة من البيانات كما طُبعت على الشهادة؛ لا تتغير بتعديل الشركة لاحقاً
    company_name_snapshot: Mapped[str] = mapped_column(String(300))
    file_no_snapshot: Mapped[str | None] = mapped_column(String(50))
    data_snapshot: Mapped[dict] = mapped_column(JSON)
    issue_date: Mapped[date] = mapped_column(Date)
    expiry_date: Mapped[date] = mapped_column(Date)
    validity_months: Mapped[int] = mapped_column(Integer)
    issued_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    issued_at: Mapped[datetime] = mapped_column(UTCDateTime)
    replaces_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("certificates.id", ondelete="RESTRICT"),
                                                          unique=True)
    pdf_storage_key: Mapped[str] = mapped_column(String(200), unique=True)
    pdf_sha256: Mapped[str] = mapped_column(String(64))
    pdf_size_bytes: Mapped[int] = mapped_column(Integer)
    # يُخزَّن SHA-256 لرمز التحقق فقط؛ الرمز نفسه في QR المطبوع على الشهادة
    verify_token_sha256: Mapped[str] = mapped_column(String(64), unique=True)

    # الحقول القابلة للتغيير (مرة واحدة فقط، من issued)
    status: Mapped[str] = mapped_column(String(16), default="issued", server_default="issued")
    status_reason: Mapped[str | None] = mapped_column(String(2000))
    status_changed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    status_changed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("certificates.id", ondelete="RESTRICT"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    events: Mapped[list[CertificateEvent]] = relationship(order_by="CertificateEvent.at", lazy="selectin",
                                                          viewonly=True)
    __mapper_args__ = {"version_id_col": version}


class CertificateEvent(UUIDPk, Base):
    """سجل الشهادة: إصدار، تنزيل، إلغاء، استبدال، تحقق. للإضافة فقط (trigger)."""
    __tablename__ = "certificate_events"
    __table_args__ = (
        CheckConstraint("type IN ('issued','downloaded','revoked','replaced','verified')", name="type"),
    )
    certificate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("certificates.id", ondelete="RESTRICT"),
                                                      index=True)
    type: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(2000))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    actor_username: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict | None] = mapped_column(JSON)
    at: Mapped[datetime] = mapped_column(UTCDateTime)
