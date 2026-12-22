"""التقارير القابلة للتصدير ولوحة التحكم.

كل تقرير: عنوان، وصلاحية عرض المجال، ونموذج فلاتر، وأعمدة، ودالة تعيد (العدد، الصفوف).
الأعداد في لوحة التحكم تُحسب بالشروط نفسها التي تستعملها القوائم (status_condition للمستندات،
status_conditions للشهادات)، فلا يختلف رقم اللوحة عن عدد سجلات القائمة المفلترة.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import (Category, Certificate, Company, CompanyDocument, DocumentType, DuplicateCandidate,
                        RegistrationRequest, User, company_categories)
from app.models.request import ACTIVE_STATUSES
from app.services import certificates as certsvc
from app.services import companies as cosvc
from app.services import documents as docsvc
from app.services import workflow as wf
from app.services.settings_store import expiring_window_days, get_value

ColType = Literal["text", "int", "date", "datetime", "bool"]
REQUEST_TYPES_AR = {"new": "تسجيل جديد", "renewal": "تجديد"}


@dataclass(frozen=True)
class Column:
    key: str
    header: str
    type: ColType = "text"
    width: int = 18  # عرض تقريبي بالأحرف (Excel) ونسبة العرض في PDF


@dataclass
class Report:
    name: str
    title: str
    permission: str
    filters: type[BaseModel]
    columns: list[Column]
    fetch: Callable[[Session, BaseModel, date, int], tuple[int, Iterable[dict]]]
    description: str = ""
    filter_labels: dict[str, str] = field(default_factory=dict)


class _Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def _blank(cls, v):
        return None if isinstance(v, str) and not v.strip() else v


# ---------------------------------------------------------------- الشركات

class CompanyFilters(_Filters):
    q: str | None = Field(None, max_length=200)
    category_id: uuid.UUID | None = None
    record_status: Literal["pending_review", "verified"] | None = None
    city: str | None = Field(None, max_length=100)
    needs_review: bool | None = None
    has_open_duplicates: bool | None = None


def _companies(db: Session, f: CompanyFilters, today: date, limit: int):
    conds = cosvc.filter_conditions(q=f.q, category_id=f.category_id, record_status=f.record_status,
                                    needs_review=f.needs_review, city=f.city,
                                    has_open_duplicates=f.has_open_duplicates)
    total = db.scalar(select(func.count(Company.id)).where(*conds)) or 0
    cats = {c.id: c.name_ar for c in db.scalars(select(Category))}

    def rows():
        for c in db.scalars(select(Company).where(*conds).order_by(Company.legal_name, Company.id).limit(limit)):
            yield {
                "file_no": c.file_no, "legal_name": c.legal_name, "trade_name": c.trade_name,
                "primary_category": cats.get(c.primary_category_id),
                "categories": "، ".join(x.name_ar for x in c.categories),
                "commercial_reg_no": c.commercial_reg_no, "tax_no": c.tax_no, "legal_form": c.legal_form,
                "activity": c.activity, "city": c.city, "address": c.address,
                "phones": "، ".join(p.number_raw for p in c.phones), "email": c.email,
                "authorized_person": c.authorized_person,
                "record_status": cosvc.RECORD_STATUS_LABELS_AR.get(c.record_status, c.record_status),
                "needs_human_review": c.needs_human_review,
                "source": " / ".join(x for x in (c.source_document, f"ص {c.source_page}" if c.source_page else None,
                                                 c.source_ref) if x),
                "updated_at": c.updated_at,
            }
    return total, rows()


COMPANY_COLUMNS = [
    Column("file_no", "رقم الملف", width=10), Column("legal_name", "الاسم القانوني", width=32),
    Column("trade_name", "الاسم التجاري", width=24), Column("primary_category", "التصنيف الرئيسي"),
    Column("categories", "التصنيفات", width=26), Column("commercial_reg_no", "رقم السجل التجاري", width=14),
    Column("tax_no", "الرقم الضريبي", width=14), Column("legal_form", "الشكل القانوني", width=14),
    Column("activity", "النشاط", width=26), Column("city", "المدينة", width=12),
    Column("address", "العنوان", width=24), Column("phones", "الهاتف", width=18), Column("email", "البريد", width=22),
    Column("authorized_person", "المفوض", width=18), Column("record_status", "حالة البيانات", width=14),
    Column("needs_human_review", "بحاجة إلى مراجعة بشرية", "bool", width=10),
    Column("source", "المصدر", width=20), Column("updated_at", "آخر تعديل", "datetime", width=17),
]

# ---------------------------------------------------------------- المستندات


class DocumentFilters(_Filters):
    status: Literal[tuple(docsvc.STATUSES)] | None = None  # type: ignore[valid-type]
    document_type_id: uuid.UUID | None = None
    company_id: uuid.UUID | None = None
    expiring_within_days: int | None = Field(None, ge=0, le=3650)


def _documents(db: Session, f: DocumentFilters, today: date, limit: int):
    window = expiring_window_days(db)
    conds = [CompanyDocument.deleted_at.is_(None), Company.deleted_at.is_(None)]
    if f.status:
        conds.append(docsvc.status_condition(f.status, today, window))
    if f.document_type_id:
        conds.append(CompanyDocument.document_type_id == f.document_type_id)
    if f.company_id:
        conds.append(CompanyDocument.company_id == f.company_id)
    if f.expiring_within_days is not None:
        conds += [CompanyDocument.expiry_date.is_not(None),
                  CompanyDocument.expiry_date <= today + timedelta(days=f.expiring_within_days)]
    base = select(CompanyDocument, Company).join(Company, Company.id == CompanyDocument.company_id).where(*conds)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0

    def rows():
        q = base.order_by(CompanyDocument.expiry_date.is_(None), CompanyDocument.expiry_date, Company.legal_name,
                          CompanyDocument.id).limit(limit)
        for d, c in db.execute(q):
            st = docsvc.compute_status(d, today, window)
            yield {"file_no": c.file_no, "company": c.legal_name, "document_type": d.document_type.name_ar,
                   "doc_no": d.doc_no, "issuer": d.issuer, "issue_date": d.issue_date, "expiry_date": d.expiry_date,
                   "days_left": docsvc.days_left(d, today), "status": docsvc.STATUS_LABELS_AR[st],
                   "versions": len(d.versions)}
    return total, rows()


DOCUMENT_COLUMNS = [
    Column("file_no", "رقم الملف", width=10), Column("company", "الشركة", width=30),
    Column("document_type", "نوع المستند", width=18), Column("doc_no", "رقم المستند", width=14),
    Column("issuer", "جهة الإصدار", width=18), Column("issue_date", "تاريخ الإصدار", "date", width=12),
    Column("expiry_date", "تاريخ الانتهاء", "date", width=12), Column("days_left", "الأيام المتبقية", "int", width=9),
    Column("status", "الحالة", width=13), Column("versions", "عدد الإصدارات المرفوعة", "int", width=9),
]

# ---------------------------------------------------------------- الطلبات


class RequestFilters(_Filters):
    status: Literal[tuple(wf.STATUS_LABELS_AR)] | None = None  # type: ignore[valid-type]
    request_type: Literal["new", "renewal"] | None = None
    active_only: bool | None = None
    created_from: date | None = None
    created_to: date | None = None


def _requests(db: Session, f: RequestFilters, today: date, limit: int):
    conds = []
    if f.status:
        conds.append(RegistrationRequest.status == f.status)
    if f.request_type:
        conds.append(RegistrationRequest.request_type == f.request_type)
    if f.active_only:
        conds.append(RegistrationRequest.status.in_(ACTIVE_STATUSES))
    tz = _tz()
    if f.created_from:
        conds.append(RegistrationRequest.created_at >= datetime.combine(f.created_from, datetime.min.time(), tz))
    if f.created_to:
        conds.append(RegistrationRequest.created_at < datetime.combine(f.created_to + timedelta(days=1),
                                                                       datetime.min.time(), tz))
    base = select(RegistrationRequest, Company).join(Company, Company.id == RegistrationRequest.company_id) \
        .where(*conds)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    users = dict(db.execute(select(User.id, User.username)).all())

    def rows():
        for r, c in db.execute(base.order_by(RegistrationRequest.created_at.desc(), RegistrationRequest.id)
                               .limit(limit)):
            yield {"request_no": r.request_no, "request_type": REQUEST_TYPES_AR.get(r.request_type, r.request_type),
                   "file_no": c.file_no, "company": c.legal_name, "status": wf.STATUS_LABELS_AR[r.status],
                   "assigned_to": users.get(r.assigned_to), "created_at": r.created_at,
                   "submitted_at": r.submitted_at, "decided_at": r.decided_at, "decision_note": r.decision_note}
    return total, rows()


REQUEST_COLUMNS = [
    Column("request_no", "رقم الطلب", width=16), Column("request_type", "نوع الطلب", width=11),
    Column("file_no", "رقم الملف", width=10), Column("company", "الشركة", width=30),
    Column("status", "الحالة", width=13), Column("assigned_to", "المسند إليه", width=14),
    Column("created_at", "تاريخ الإنشاء", "datetime", width=17),
    Column("submitted_at", "تاريخ الإحالة", "datetime", width=17),
    Column("decided_at", "تاريخ القرار", "datetime", width=17), Column("decision_note", "ملاحظة القرار", width=26),
]

# ---------------------------------------------------------------- الشهادات


class CertificateFilters(_Filters):
    status: Literal["valid", "expired", "revoked", "replaced"] | None = None
    expiring_within_days: int | None = Field(None, ge=0, le=3650)
    issued_from: date | None = None
    issued_to: date | None = None


def _certificates(db: Session, f: CertificateFilters, today: date, limit: int):
    conds = []
    if f.status:
        conds += certsvc.status_conditions(f.status, today)
    if f.expiring_within_days is not None:
        conds += [Certificate.status == "issued", Certificate.expiry_date >= today,
                  Certificate.expiry_date <= today + timedelta(days=f.expiring_within_days)]
    if f.issued_from:
        conds.append(Certificate.issue_date >= f.issued_from)
    if f.issued_to:
        conds.append(Certificate.issue_date <= f.issued_to)
    total = db.scalar(select(func.count(Certificate.id)).where(*conds)) or 0

    def rows():
        for c in db.scalars(select(Certificate).where(*conds)
                            .order_by(Certificate.issue_date.desc(), Certificate.serial_no).limit(limit)):
            st = certsvc.display_status(c, today)
            yield {"serial_no": c.serial_no, "company": c.company_name_snapshot, "file_no": c.file_no_snapshot,
                   "issue_date": c.issue_date, "expiry_date": c.expiry_date,
                   "days_left": (c.expiry_date - today).days if st == "valid" else None,
                   "status": certsvc.STATUS_LABELS_AR[st], "status_reason": c.status_reason}
    return total, rows()


CERTIFICATE_COLUMNS = [
    Column("serial_no", "رقم الشهادة", width=22), Column("company", "الشركة (كما في الشهادة)", width=30),
    Column("file_no", "رقم الملف", width=10), Column("issue_date", "تاريخ الإصدار", "date", width=12),
    Column("expiry_date", "تاريخ الانتهاء", "date", width=12), Column("days_left", "الأيام المتبقية", "int", width=9),
    Column("status", "الحالة", width=10), Column("status_reason", "سبب الإلغاء/الاستبدال", width=28),
]

# ---------------------------------------------------------------- ما ينتهي قريباً (مستندات وشهادات معاً)


class ExpiringFilters(_Filters):
    within_days: int | None = Field(None, ge=0, le=3650, description="الافتراضي: أكبر عتبة تنبيه")
    include_expired: bool = True
    kind: Literal["all", "documents", "certificates"] = "all"


def _expiring(db: Session, f: ExpiringFilters, today: date, limit: int):
    within = f.within_days if f.within_days is not None else expiring_window_days(db)
    horizon = today + timedelta(days=within)
    window = expiring_window_days(db)
    items: list[dict] = []
    if f.kind in ("all", "documents"):
        conds = [CompanyDocument.deleted_at.is_(None), Company.deleted_at.is_(None),
                 CompanyDocument.verification_status == "verified", CompanyDocument.expiry_date.is_not(None),
                 CompanyDocument.expiry_date <= horizon]
        if not f.include_expired:
            conds.append(CompanyDocument.expiry_date >= today)
        for d, c in db.execute(select(CompanyDocument, Company)
                               .join(Company, Company.id == CompanyDocument.company_id).where(*conds)):
            items.append({"kind": "مستند", "item": d.document_type.name_ar + (f" {d.doc_no}" if d.doc_no else ""),
                          "file_no": c.file_no, "company": c.legal_name, "expiry_date": d.expiry_date,
                          "days_left": (d.expiry_date - today).days,
                          "status": docsvc.STATUS_LABELS_AR[docsvc.compute_status(d, today, window)]})
    if f.kind in ("all", "certificates"):
        conds = [Certificate.status == "issued", Certificate.expiry_date <= horizon]
        if not f.include_expired:
            conds.append(Certificate.expiry_date >= today)
        for c in db.scalars(select(Certificate).where(*conds)):
            items.append({"kind": "شهادة", "item": c.serial_no, "file_no": c.file_no_snapshot,
                          "company": c.company_name_snapshot, "expiry_date": c.expiry_date,
                          "days_left": (c.expiry_date - today).days,
                          "status": certsvc.STATUS_LABELS_AR[certsvc.display_status(c, today)]})
    items.sort(key=lambda r: (r["expiry_date"], r["company"] or "", r["item"]))
    return len(items), iter(items[:limit])


EXPIRING_COLUMNS = [
    Column("kind", "النوع", width=8), Column("item", "البيان", width=24), Column("file_no", "رقم الملف", width=10),
    Column("company", "الشركة", width=32), Column("expiry_date", "تاريخ الانتهاء", "date", width=12),
    Column("days_left", "الأيام المتبقية (سالب = منتهٍ)", "int", width=12), Column("status", "الحالة", width=12),
]


def _tz():
    from app.core.time import local_tz
    return local_tz()


REPORTS: dict[str, Report] = {r.name: r for r in [
    Report("companies", "سجل الشركات", "companies.view", CompanyFilters, COMPANY_COLUMNS, _companies,
           "الشركات غير المحذوفة مع بياناتها الأساسية ومصدر كل سجل"),
    Report("documents", "المستندات وحالاتها", "documents.view", DocumentFilters, DOCUMENT_COLUMNS, _documents,
           "مستندات الشركات بحالتها المحسوبة اليوم بتوقيت طرابلس"),
    Report("requests", "طلبات التسجيل", "requests.view", RequestFilters, REQUEST_COLUMNS, _requests),
    Report("certificates", "الشهادات", "certificates.view", CertificateFilters, CERTIFICATE_COLUMNS, _certificates,
           "بيانات الشهادات كما صدرت، وحالتها اليوم"),
    Report("expiring", "ما ينتهي قريباً", "documents.view", ExpiringFilters, EXPIRING_COLUMNS, _expiring,
           "المستندات المتحقق منها والشهادات الصادرة التي تنتهي خلال المدة المحددة (أو انتهت)"),
]}

FILTER_LABELS_AR = {
    "q": "نص البحث", "category_id": "التصنيف", "record_status": "حالة البيانات", "city": "المدينة",
    "needs_review": "بحاجة إلى مراجعة", "has_open_duplicates": "اشتباه تكرار مفتوح", "status": "الحالة",
    "document_type_id": "نوع المستند", "company_id": "الشركة", "expiring_within_days": "ينتهي خلال (يوم)",
    "request_type": "نوع الطلب", "active_only": "النشطة فقط", "created_from": "أُنشئ من", "created_to": "أُنشئ حتى",
    "issued_from": "صدرت من", "issued_to": "صدرت حتى", "within_days": "خلال (يوم)",
    "include_expired": "يشمل المنتهي", "kind": "النوع",
}

_KIND_AR = {"all": "المستندات والشهادات", "documents": "المستندات", "certificates": "الشهادات"}


def value_label(report: str, key: str, value) -> str:
    """قيمة الفلتر بالعربية كما تُطبع في رأس التقرير المصدَّر."""
    maps = {
        "status": {"documents": docsvc.STATUS_LABELS_AR, "certificates": certsvc.STATUS_LABELS_AR,
                   "requests": wf.STATUS_LABELS_AR}.get(report, {}),
        "record_status": cosvc.RECORD_STATUS_LABELS_AR, "request_type": REQUEST_TYPES_AR, "kind": _KIND_AR,
    }.get(key, {})
    return maps.get(value, str(value))


# ---------------------------------------------------------------- لوحة التحكم

def dashboard(db: Session, today: date, perms: set[str]) -> dict:
    window = expiring_window_days(db)
    thresholds = sorted(get_value(db, "alerts.thresholds_days") or [90, 60, 30, 15, 7])
    out: dict = {"today": today, "thresholds_days": thresholds}

    if "companies.view" in perms:
        live = Company.deleted_at.is_(None)
        by_status = dict(db.execute(select(Company.record_status, func.count(Company.id)).where(live)
                                    .group_by(Company.record_status)).all())
        open_dups = db.scalar(select(func.count(DuplicateCandidate.id)).where(DuplicateCandidate.status == "open")) or 0
        by_cat = db.execute(
            select(Category.id, Category.name_ar, func.count(Company.id))
            .select_from(Category)
            .join(company_categories, company_categories.c.category_id == Category.id)
            .join(Company, Company.id == company_categories.c.company_id).where(live)
            .group_by(Category.id, Category.name_ar, Category.sort_order).order_by(Category.sort_order)).all()
        no_cat = db.scalar(select(func.count(Company.id)).where(
            live, ~Company.id.in_(select(company_categories.c.company_id)))) or 0
        out["companies"] = {
            "total": sum(by_status.values()),
            "by_status": [{"status": k, "label": cosvc.RECORD_STATUS_LABELS_AR.get(k, k), "count": v}
                                 for k, v in sorted(by_status.items())],
            "needs_human_review": db.scalar(select(func.count(Company.id))
                                            .where(live, Company.needs_human_review.is_(True))) or 0,
            "open_duplicate_candidates": open_dups,
            "by_category": [{"category_id": i, "name": n, "count": c} for i, n, c in by_cat],
            "without_category": no_cat,
        }

    if "documents.view" in perms:
        base = [CompanyDocument.deleted_at.is_(None),
                CompanyDocument.company_id.in_(select(Company.id).where(Company.deleted_at.is_(None)))]
        statuses = []
        for st in docsvc.STATUSES:
            n = db.scalar(select(func.count(CompanyDocument.id))
                          .where(*base, docsvc.status_condition(st, today, window))) or 0
            statuses.append({"status": st, "label": docsvc.STATUS_LABELS_AR[st], "count": n})
        out["documents"] = {"total": db.scalar(select(func.count(CompanyDocument.id)).where(*base)) or 0,
                            "by_status": statuses,
                            "expiry_buckets": _buckets(db, CompanyDocument.expiry_date, thresholds, today,
                                                       [*base, CompanyDocument.verification_status == "verified"])}

    if "requests.view" in perms:
        by = dict(db.execute(select(RegistrationRequest.status, func.count(RegistrationRequest.id))
                             .group_by(RegistrationRequest.status)).all())
        out["requests"] = {
            "total": sum(by.values()),
            "active": sum(v for k, v in by.items() if k in ACTIVE_STATUSES),
            "unassigned_active": db.scalar(select(func.count(RegistrationRequest.id)).where(
                RegistrationRequest.status.in_([s for s in ACTIVE_STATUSES if s != "suspended"]),
                RegistrationRequest.assigned_to.is_(None))) or 0,
            "by_status": [{"status": k, "label": wf.STATUS_LABELS_AR[k], "count": by.get(k, 0)}
                          for k in wf.STATUS_LABELS_AR],
        }

    if "certificates.view" in perms:
        counts = {st: db.scalar(select(func.count(Certificate.id)).where(*certsvc.status_conditions(st, today))) or 0
                  for st in ("valid", "expired", "revoked", "replaced")}
        year_start = date(today.year, 1, 1)
        out["certificates"] = {
            "total": sum(counts.values()),
            "by_status": [{"status": k, "label": certsvc.STATUS_LABELS_AR[k], "count": v} for k, v in counts.items()],
            "issued_this_year": db.scalar(select(func.count(Certificate.id))
                                          .where(Certificate.issue_date >= year_start)) or 0,
            "expiry_buckets": _buckets(db, Certificate.expiry_date, thresholds, today,
                                       [Certificate.status == "issued"]),
        }
    return out


def _buckets(db: Session, col, thresholds: list[int], today: date, conds: list) -> list[dict]:
    """توزيع على العتبات: «منتهٍ»، ثم 0–7، 8–15، … حتى أكبر عتبة. الفئات لا تتداخل ومجموعها = كل ما ينتهي
    خلال أكبر عتبة أو انتهى."""
    out = [{"label": "منتهٍ", "from_days": None, "to_days": -1,
            "count": db.scalar(select(func.count()).where(*conds, col < today)) or 0}]
    lo = 0
    for t in thresholds:
        n = db.scalar(select(func.count()).where(*conds, col >= today + timedelta(days=lo),
                                                 col <= today + timedelta(days=t))) or 0
        out.append({"label": f"{lo}–{t} يوماً", "from_days": lo, "to_days": t, "count": n})
        lo = t + 1
    return out


def quick_search(db: Session, q: str, perms: set[str], limit: int) -> dict:
    """بحث سريع موحد عبر الشركات والطلبات والشهادات والمستندات، كلٌّ بحسب صلاحية المستخدم."""
    out: dict = {}
    raw = q.strip()
    tc = cosvc.text_condition(raw)
    matching_companies = select(Company.id).where(Company.deleted_at.is_(None), tc) if tc is not None else None
    if "companies.view" in perms and tc is not None:
        conds = [Company.deleted_at.is_(None), tc]
        total = db.scalar(select(func.count(Company.id)).where(*conds)) or 0
        items = db.scalars(select(Company).where(*conds).order_by(Company.legal_name, Company.id).limit(limit))
        out["companies"] = {"total": total, "items": [
            {"id": c.id, "title": c.legal_name, "subtitle": " · ".join(x for x in (
                f"ملف {c.file_no}" if c.file_no else None, c.trade_name, c.city) if x),
             "status_ar": cosvc.RECORD_STATUS_LABELS_AR.get(c.record_status)} for c in items]}
    like = f"%{_escape_like(raw)}%"
    if "requests.view" in perms:
        alts = [RegistrationRequest.request_no.ilike(like, escape="\\")]
        if matching_companies is not None:
            alts.append(RegistrationRequest.company_id.in_(matching_companies))
        base = select(RegistrationRequest, Company).join(Company, Company.id == RegistrationRequest.company_id) \
            .where(or_(*alts))
        total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = db.execute(base.order_by(RegistrationRequest.created_at.desc()).limit(limit)).all()
        out["requests"] = {"total": total, "items": [
            {"id": r.id, "title": r.request_no, "subtitle": c.legal_name, "status_ar": wf.STATUS_LABELS_AR[r.status]}
            for r, c in rows]}
    if "certificates.view" in perms:
        alts = [Certificate.serial_no.ilike(like, escape="\\"), Certificate.file_no_snapshot == raw]
        if matching_companies is not None:
            alts.append(Certificate.company_id.in_(matching_companies))
        conds = [or_(*alts)]
        total = db.scalar(select(func.count(Certificate.id)).where(*conds)) or 0
        today = _today()
        out["certificates"] = {"total": total, "items": [
            {"id": c.id, "title": c.serial_no, "subtitle": c.company_name_snapshot,
             "status_ar": certsvc.STATUS_LABELS_AR[certsvc.display_status(c, today)]}
            for c in db.scalars(select(Certificate).where(*conds).order_by(Certificate.issued_at.desc()).limit(limit))]}
    if "documents.view" in perms:
        conds = [CompanyDocument.deleted_at.is_(None), Company.deleted_at.is_(None), CompanyDocument.doc_no == raw]
        base = select(CompanyDocument, Company, DocumentType.name_ar) \
            .join(Company, Company.id == CompanyDocument.company_id) \
            .join(DocumentType, DocumentType.id == CompanyDocument.document_type_id).where(*conds)
        total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
        today, window = _today(), expiring_window_days(db)
        out["documents"] = {"total": total, "items": [
            {"id": d.id, "company_id": c.id, "title": f"{t} {d.doc_no}", "subtitle": c.legal_name,
             "status_ar": docsvc.STATUS_LABELS_AR[docsvc.compute_status(d, today, window)]}
            for d, c, t in db.execute(base.limit(limit))]}
    return out


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _today() -> date:
    from app.core.time import today_local
    return today_local()
