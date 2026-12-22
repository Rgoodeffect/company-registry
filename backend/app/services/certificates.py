"""إصدار الشهادات وإلغاؤها واستبدالها.

القواعد:
- لا إصدار ما دامت مدة الصلاحية أو صيغة الرقم المتسلسل غير مضبوطة بقرار إداري (لا قيمة افتراضية).
- الشهادة لا تُعدَّل بعد صدورها. التصحيح = استبدال بشهادة جديدة برقم جديد، والقديمة تبقى «مستبدلة».
- من اعتمد الطلب لا يصدر شهادته ولا يستبدلها (فصل المهام).
- ملف PDF يُولَّد مرة واحدة ويُحفظ مع بصمته؛ التنزيل يعيد الملف نفسه بعد التحقق من البصمة.
"""
from __future__ import annotations

import calendar
import hashlib
import re
import secrets
import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.time import today_local, utcnow
from app.models import (Certificate, CertificateEvent, CertificateSequence, Company,
                        RegistrationRequest, User)
from app.services import workflow as wf
from app.services.settings_store import get_value

STATUS_LABELS_AR = {"valid": "سارية", "expired": "منتهية", "revoked": "ملغاة", "replaced": "مستبدلة"}
EVENT_LABELS_AR = {"issued": "إصدار", "downloaded": "تنزيل", "revoked": "إلغاء", "replaced": "استبدال",
                   "verified": "تحقق"}

# ---------- صيغة الرقم المتسلسل ----------
# لغة قوالب مقيدة عمداً (لا str.format على نص يدخله مستخدم): {year} و{seq} أو {seq:0Nd}
_TOKEN = re.compile(r"\{(year|seq(?::0([1-9]|1[0-2])d)?)\}")
_LITERAL = re.compile(r"^[A-Za-z0-9\u0621-\u064A\-_/.]*$")


def validate_serial_format(fmt: str) -> None:
    if not isinstance(fmt, str) or not 1 <= len(fmt) <= 64:
        raise ValueError("الصيغة نص من 1 إلى 64 حرفاً")
    tokens = [m.group(1) for m in _TOKEN.finditer(fmt)]
    literal = _TOKEN.sub("", fmt)
    if "{" in literal or "}" in literal:
        raise ValueError("المتغيرات المسموحة فقط: {year} و{seq} أو {seq:06d}")
    if not _LITERAL.match(literal):
        raise ValueError("الأحرف المسموحة خارج المتغيرات: حروف وأرقام و - _ / .")
    if sum(t.startswith("seq") for t in tokens) != 1:
        raise ValueError("يجب أن تحتوي الصيغة {seq} مرة واحدة بالضبط")
    if tokens.count("year") > 1:
        raise ValueError("{year} مرة واحدة على الأكثر")


def format_serial(fmt: str, year: int, seq: int) -> str:
    def sub(m: re.Match) -> str:
        if m.group(1) == "year":
            return f"{year:04d}"
        width = int(m.group(2)) if m.group(2) else 0
        return f"{seq:0{width}d}" if width else str(seq)
    return _TOKEN.sub(sub, fmt)


def next_serial(db: Session, fmt: str) -> str:
    """رقم متسلسل بلا تكرار ولا فجوات حتى مع التزامن: صف العدّاد يُقفل حتى نهاية المعاملة."""
    year = today_local().year
    seq_year = year if "{year}" in fmt else 0
    ins = (pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert)(CertificateSequence)
    db.execute(ins.values(year=seq_year, last_value=0).on_conflict_do_nothing(index_elements=["year"]))
    seq = db.scalars(select(CertificateSequence).where(CertificateSequence.year == seq_year)
                     .with_for_update()).one()
    seq.last_value += 1
    db.flush()
    return format_serial(fmt, year, seq.last_value)


# ---------- التواريخ والحالة ----------

def add_months(d: date, months: int) -> date:
    """إضافة أشهر تقويمية؛ إن لم يوجد اليوم في الشهر الناتج يُؤخذ آخر يوم فيه (31 يناير + 1 = 28/29 فبراير)."""
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def display_status(cert: Certificate, today: date | None = None) -> str:
    if cert.status != "issued":
        return cert.status
    return "expired" if cert.expiry_date < (today or today_local()) else "valid"


def status_conditions(status: str, today: date) -> list:
    """شروط SQL مكافئة لـ display_status."""
    if status == "valid":
        return [Certificate.status == "issued", Certificate.expiry_date >= today]
    if status == "expired":
        return [Certificate.status == "issued", Certificate.expiry_date < today]
    return [Certificate.status == status]


def current_valid(db: Session, company_id: uuid.UUID, today: date | None = None) -> Certificate | None:
    today = today or today_local()
    return db.scalars(select(Certificate).where(
        Certificate.company_id == company_id, Certificate.status == "issued", Certificate.expiry_date >= today)
        .order_by(Certificate.issued_at.desc())).first()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def verify_url(token: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/verify/{token}"


# ---------- الشروط المسبقة ----------

def _config_problems(db: Session) -> list[str]:
    problems = []
    months = get_value(db, "certificate.validity_months")
    if not months:
        problems.append("مدة صلاحية الشهادة غير مضبوطة: تُحدَّد بقرار إداري في الإعدادات قبل أي إصدار")
    if not get_value(db, "certificate.serial_format"):
        problems.append("صيغة الرقم المتسلسل للشهادة غير مضبوطة: تُحدَّد بقرار إداري في الإعدادات")
    if not get_settings().public_base_url:
        problems.append("عنوان المنظومة PUBLIC_BASE_URL غير مضبوط في بيئة التشغيل (يلزم لرمز QR)")
    return problems


def issuance_problems(db: Session, req: RegistrationRequest) -> list[str]:
    """ما يمنع إصدار شهادة لطلب معتمد. يُعاد فحص اكتمال الطلب لأن مستنداً قد ينتهي بعد الاعتماد."""
    problems = _config_problems(db) + wf.readiness_problems(db, req)
    existing = current_valid(db, req.company_id)
    if existing is not None and req.request_type == "new":
        problems.append(f"للشركة شهادة سارية رقم {existing.serial_no} حتى {existing.expiry_date.isoformat()}: "
                        "لتصحيحها استخدم الاستبدال، ولتجديدها أنشئ طلب تجديد")
    return problems


def replacement_problems(db: Session, cert: Certificate) -> list[str]:
    problems = [p for p in _config_problems(db) if "مدة صلاحية" not in p]  # الاستبدال يحتفظ بمدة الأصل
    if cert.status != "issued":
        problems.append(f"الشهادة «{STATUS_LABELS_AR[cert.status]}» ولا تُستبدل")
    elif cert.expiry_date <= today_local():
        problems.append("الشهادة منتهية أو تنتهي اليوم: يلزم طلب تجديد لا استبدال")
    company = db.get(Company, cert.company_id)
    if company is None or company.deleted_at is not None:
        problems.append("الشركة محذوفة")
    else:
        if company.record_status != "verified":
            problems.append("بيانات الشركة لم تُعتمد بعد من مراجع البيانات: يُصحَّح السجل ويُعتمد أولاً")
        problems += [p for p in wf.readiness_problems(db, db.get(RegistrationRequest, cert.request_id))
                     if "تكرار" in p]
    return problems


# ---------- اللقطة والملف ----------

def build_snapshot(db: Session, company: Company, req: RegistrationRequest) -> dict:
    cats = sorted(company.categories, key=lambda c: (c.id != company.primary_category_id, c.sort_order, c.name_ar))
    return {
        "legal_name": company.legal_name,
        "trade_name": company.trade_name,
        "file_no": company.file_no,
        "commercial_reg_no": company.commercial_reg_no,
        "tax_no": company.tax_no,
        "legal_form": company.legal_form,
        "categories": [c.name_ar for c in cats],
        "activity": company.activity,
        "city": company.city,
        "address": company.address,
        "request_no": req.request_no,
        "request_type": req.request_type,
        "company_version": company.version,
    }


def _store_pdf(pdf: bytes, keys: list[str]) -> tuple[str, str]:
    from app.storage import get_storage
    key = get_storage().put(pdf)
    keys.append(key)  # يحذفه المستدعي إن فشلت المعاملة بعد الكتابة
    return key, hashlib.sha256(pdf).hexdigest()


def _new_certificate(db: Session, *, req: RegistrationRequest, company: Company, user: User, serial: str,
                     issue: date, expiry: date, months: int, replaces: Certificate | None,
                     keys: list[str]) -> Certificate:
    from app.services.certificate_pdf import render_certificate_pdf
    token = secrets.token_urlsafe(32)
    snapshot = build_snapshot(db, company, req)
    if replaces is not None:
        snapshot["replaces_serial_no"] = replaces.serial_no
    pdf = render_certificate_pdf(
        serial_no=serial, snapshot=snapshot, issue_date=issue, expiry_date=expiry, verify_url=verify_url(token),
        statement=get_value(db, "certificate.statement_ar"), test_copy=get_settings().app_env != "production")
    key, digest = _store_pdf(pdf, keys)
    cert = Certificate(id=uuid.uuid4(), serial_no=serial, company_id=company.id, request_id=req.id,
                       company_name_snapshot=company.legal_name, file_no_snapshot=company.file_no,
                       data_snapshot=snapshot, issue_date=issue, expiry_date=expiry, validity_months=months,
                       issued_by=user.id, issued_at=utcnow(), replaces_id=replaces.id if replaces else None,
                       pdf_storage_key=key, pdf_sha256=digest, pdf_size_bytes=len(pdf),
                       verify_token_sha256=hash_token(token), status="issued")
    db.add(cert)
    return cert


def add_event(db: Session, cert: Certificate, type_: str, user: User | None, *, reason: str | None = None,
              details: dict | None = None) -> CertificateEvent:
    ev = CertificateEvent(certificate_id=cert.id, type=type_, reason=reason, actor_id=getattr(user, "id", None),
                          actor_username=getattr(user, "username", None), details=details, at=utcnow())
    db.add(ev)
    db.flush()
    db.expire(cert, ["events"])
    return ev


def issue(db: Session, req: RegistrationRequest, user: User, keys: list[str]) -> Certificate:
    """keys: تُضاف إليها مفاتيح الملفات المكتوبة ليحذفها المستدعي إن فشل حفظ المعاملة."""
    problems = issuance_problems(db, req)
    if problems:
        raise wf.WorkflowError(409, "لا يمكن إصدار الشهادة", problems)
    months = int(get_value(db, "certificate.validity_months"))
    serial = next_serial(db, get_value(db, "certificate.serial_format"))
    today = today_local()
    company = db.get(Company, req.company_id)
    cert = _new_certificate(db, req=req, company=company, user=user, serial=serial, issue=today,
                            expiry=add_months(today, months), months=months, replaces=None, keys=keys)
    db.flush()
    add_event(db, cert, "issued", user, details={"request_no": req.request_no})
    return cert


def replace(db: Session, old: Certificate, user: User, reason: str, keys: list[str]) -> Certificate:
    """شهادة جديدة برقم جديد ببيانات الشركة المعتمدة الآن، بتاريخ الانتهاء نفسه (الاستبدال لا يمدد الصلاحية)."""
    problems = replacement_problems(db, old)
    if problems:
        raise wf.WorkflowError(409, "لا يمكن استبدال الشهادة", problems)
    req = db.get(RegistrationRequest, old.request_id)
    problem = wf.separation_problem(db, req, user, "issue")
    if problem:
        raise wf.WorkflowError(403, problem)
    serial = next_serial(db, get_value(db, "certificate.serial_format"))
    company = db.get(Company, old.company_id)
    new = _new_certificate(db, req=req, company=company, user=user, serial=serial, issue=today_local(),
                           expiry=old.expiry_date, months=old.validity_months, replaces=old, keys=keys)
    db.flush()
    old.status, old.status_reason, old.replaced_by_id = "replaced", reason, new.id
    old.status_changed_at, old.status_changed_by = utcnow(), user.id
    db.flush()
    add_event(db, old, "replaced", user, reason=reason, details={"replaced_by": serial})
    add_event(db, new, "issued", user, reason=reason, details={"replaces": old.serial_no})
    return new


def revoke(db: Session, cert: Certificate, user: User, reason: str) -> None:
    if cert.status != "issued":
        raise wf.WorkflowError(409, f"الشهادة «{STATUS_LABELS_AR[cert.status]}» ولا تُلغى")
    cert.status, cert.status_reason, cert.status_changed_at, cert.status_changed_by = "revoked", reason, utcnow(), user.id
    db.flush()
    add_event(db, cert, "revoked", user, reason=reason)

