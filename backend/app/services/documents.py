"""حالة المستند تُحسب عند القراءة بتوقيت طرابلس (وثيقة التحليل §2.2)، ولا تُخزَّن."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import and_, exists, not_, or_, select

from app.models import CompanyDocument, DocumentType, DocumentVersion

STATUS_LABELS_AR = {
    "not_attached": "غير مرفق",
    "rejected": "مرفوض",
    "pending_review": "قيد المراجعة",
    "expiry_unset": "غير محدد",
    "expired": "منتهٍ",
    "expiring_soon": "ينتهي قريباً",
    "valid": "ساري",
}
STATUSES = tuple(STATUS_LABELS_AR)


def compute_status(doc: CompanyDocument | None, today: date, window_days: int) -> str:
    if doc is None or not doc.versions:
        return "not_attached"
    if doc.verification_status == "rejected":
        return "rejected"
    if doc.verification_status == "pending":
        return "pending_review"
    if doc.expiry_date is None:
        return "expiry_unset" if doc.document_type.has_expiry else "valid"
    if doc.expiry_date < today:
        return "expired"
    if (doc.expiry_date - today).days <= window_days:
        return "expiring_soon"
    return "valid"


def days_left(doc: CompanyDocument, today: date) -> int | None:
    return (doc.expiry_date - today).days if doc.expiry_date else None


def status_condition(status: str, today: date, window_days: int):
    """شرط SQL مكافئ لـ compute_status، للفلترة والتقارير."""
    has_file = exists().where(DocumentVersion.document_id == CompanyDocument.id)
    verified = and_(has_file, CompanyDocument.verification_status == "verified")
    has_expiry = select(DocumentType.has_expiry).where(DocumentType.id == CompanyDocument.document_type_id) \
        .scalar_subquery()
    soon = today + timedelta(days=window_days)
    return {
        "not_attached": not_(has_file),
        "rejected": and_(has_file, CompanyDocument.verification_status == "rejected"),
        "pending_review": and_(has_file, CompanyDocument.verification_status == "pending"),
        "expiry_unset": and_(verified, CompanyDocument.expiry_date.is_(None), has_expiry.is_(True)),
        "expired": and_(verified, CompanyDocument.expiry_date < today),
        "expiring_soon": and_(verified, CompanyDocument.expiry_date >= today, CompanyDocument.expiry_date <= soon),
        "valid": and_(verified, or_(CompanyDocument.expiry_date > soon,
                                    and_(CompanyDocument.expiry_date.is_(None), has_expiry.is_(False)))),
    }[status]


DOC_AUDITED_FIELDS = ("doc_no", "issuer", "issue_date", "expiry_date", "notes", "verification_status")


def snapshot(d: CompanyDocument) -> dict:
    out = {}
    for f in DOC_AUDITED_FIELDS:
        v = getattr(d, f)
        out[f] = v.isoformat() if isinstance(v, date) else v
    return out
