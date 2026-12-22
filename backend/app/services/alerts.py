"""مهمة التنبيهات اليومية: انتهاء المستندات والشهادات عند العتبات (الافتراضي 90/60/30/15/7 يوماً).

القواعد:
- لكل كيان تُحسب «العتبة الحالية»: أصغر عتبة لا تقل عن الأيام المتبقية، أو 0 إن انتهى فعلاً.
  لذلك مستند أُدخل وقد بقي له 5 أيام يصله تنبيه واحد (عتبة 7) لا خمسة تنبيهات دفعة واحدة.
- تنبيه واحد لكل (مستخدم، نوع، كيان، عتبة، تاريخ انتهاء): القيد الفريد في قاعدة البيانات يضمن عدم
  التكرار مهما تكرر التشغيل.
- حين يصدر تنبيه بعتبة أقرب يُغلق التنبيه الأبعد للكيان نفسه، وحين يُجدَّد الكيان (تغير تاريخ انتهائه)
  أو لا يعود منطبقاً (حُذف، أُلغيت الشهادة أو استُبدلت، صدرت للشركة شهادة أحدث) تُغلق تنبيهاته.
- المستندات المعنية: المتحقق منها فقط (حالتها «ساري/ينتهي قريباً/منتهٍ»). المستند قيد المراجعة أو المرفوض
  يظهر في قوائم المتابعة بحالته، لا في تنبيهات الانتهاء.
- الشهادات المعنية: الصادرة (غير الملغاة أو المستبدلة)، ما لم تكن للشركة شهادة صادرة أحدث انتهاءً
  (تجديد سابق لأوانه) فلا معنى للتنبيه عن القديمة.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import and_, exists, select, text, update
from sqlalchemy.orm import Session, aliased

from app.core.time import today_local, utcnow
from app.models import (AlertRun, Certificate, Company, CompanyDocument, DocumentType, Notification, Role,
                        User)
from app.services import audit
from app.services.settings_store import get_value

KIND_LABELS_AR = {"document_expiry": "انتهاء مستند", "certificate_expiry": "انتهاء شهادة"}
_PG_LOCK_KEY = 7_302_406  # قفل استشاري يمنع تشغيلين متزامنين على PostgreSQL


@dataclass(frozen=True)
class Candidate:
    kind: str
    entity_type: str
    entity_id: uuid.UUID
    company_id: uuid.UUID
    due_date: date
    level: int
    title: str
    body: str


def alert_level(days_left: int, thresholds: list[int]) -> int | None:
    """0 إن انتهى، وإلا أصغر عتبة ≥ الأيام المتبقية، أو None إن كان أبعد من أكبر عتبة."""
    if days_left < 0:
        return 0
    hits = [t for t in thresholds if days_left <= t]
    return min(hits) if hits else None


def _when(days_left: int) -> str:
    if days_left < 0:
        return f"انتهى منذ {-days_left} يوم" if days_left < -1 else "انتهى أمس"
    if days_left == 0:
        return "ينتهي اليوم"
    return f"يتبقى {days_left} يوم"


def _company_label(c: Company) -> str:
    return f"{c.legal_name}" + (f" (ملف {c.file_no})" if c.file_no else "")


def collect_candidates(db: Session, today: date, thresholds: list[int]) -> tuple[list[Candidate], int, int]:
    horizon = today + timedelta(days=max(thresholds))
    out: list[Candidate] = []
    docs = db.execute(
        select(CompanyDocument, Company, DocumentType.name_ar)
        .join(Company, Company.id == CompanyDocument.company_id)
        .join(DocumentType, DocumentType.id == CompanyDocument.document_type_id)
        .where(CompanyDocument.deleted_at.is_(None), Company.deleted_at.is_(None),
               CompanyDocument.verification_status == "verified",
               CompanyDocument.expiry_date.is_not(None), CompanyDocument.expiry_date <= horizon)).all()
    for d, c, type_name in docs:
        days_left = (d.expiry_date - today).days
        level = alert_level(days_left, thresholds)
        title = f"{'انتهى' if level == 0 else 'يقترب انتهاء'} {type_name} — {c.legal_name}"
        body = (f"{type_name}{' رقم ' + d.doc_no if d.doc_no else ''} لشركة {_company_label(c)}: "
                f"تاريخ الانتهاء {d.expiry_date.isoformat()}، {_when(days_left)}.")
        out.append(Candidate("document_expiry", "company_document", d.id, c.id, d.expiry_date, level,
                             title[:300], body[:1000]))
    newer = aliased(Certificate)
    certs = db.execute(
        select(Certificate, Company)
        .join(Company, Company.id == Certificate.company_id)
        .where(Certificate.status == "issued", Company.deleted_at.is_(None), Certificate.expiry_date <= horizon,
               ~exists().where(newer.company_id == Certificate.company_id, newer.status == "issued",
                               newer.expiry_date > Certificate.expiry_date))).all()
    for cert, c in certs:
        days_left = (cert.expiry_date - today).days
        level = alert_level(days_left, thresholds)
        title = f"{'انتهت' if level == 0 else 'يقترب انتهاء'} شهادة التسجيل {cert.serial_no} — {c.legal_name}"
        body = (f"شهادة التسجيل {cert.serial_no} لشركة {_company_label(c)}: تاريخ الانتهاء "
                f"{cert.expiry_date.isoformat()}، {_when(days_left)}.")
        out.append(Candidate("certificate_expiry", "certificate", cert.id, c.id, cert.expiry_date, level,
                             title[:300], body[:1000]))
    return out, len(docs), len(certs)


def recipients(db: Session) -> dict[str, list[uuid.UUID]]:
    roles_by_kind: dict[str, list[str]] = get_value(db, "alerts.recipient_roles") or {}
    result = {}
    for kind, role_codes in roles_by_kind.items():
        if not role_codes:
            result[kind] = []
            continue
        result[kind] = list(db.scalars(
            select(User.id).where(User.is_active.is_(True), User.roles.any(Role.code.in_(role_codes)))
            .order_by(User.id)))
    return result


def _close(db: Session, conds, reason: str, now) -> int:
    res = db.execute(update(Notification).where(Notification.closed_at.is_(None), *conds)
                     .values(closed_at=now, closed_reason=reason).execution_options(synchronize_session=False))
    return res.rowcount or 0


def run_alerts(db: Session, *, trigger: str = "scheduled", user: User | None = None,
               today: date | None = None, ctx=None) -> AlertRun:
    """يُشغّل المهمة ويُثبّت النتيجة. آمن للتكرار والتوازي."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _PG_LOCK_KEY})
    today = today or today_local()
    now = utcnow()
    thresholds = sorted(get_value(db, "alerts.thresholds_days") or [90, 60, 30, 15, 7], reverse=True)
    run = AlertRun(run_date=today, trigger=trigger, triggered_by=getattr(user, "id", None), status="running",
                   started_at=now, thresholds=",".join(map(str, thresholds)))
    db.add(run)
    db.flush()

    candidates, n_docs, n_certs = collect_candidates(db, today, thresholds)
    by_kind = recipients(db)
    current = {(c.entity_id, c.due_date) for c in candidates}
    closed = 0

    # 1) ما لم يعد ينطبق: تجدد (تاريخ انتهاء مختلف) أو خرج من النطاق كلياً
    open_rows = db.execute(select(Notification.id, Notification.entity_id, Notification.due_date)
                           .where(Notification.closed_at.is_(None))).all()
    live_entities = {c.entity_id: c.due_date for c in candidates}
    renewed, gone = [], []
    for nid, eid, due in open_rows:
        if (eid, due) in current:
            continue
        (renewed if eid in live_entities or _still_exists_with_other_due(db, eid, due) else gone).append(nid)
    if renewed:
        closed += _close(db, [Notification.id.in_(renewed)], "renewed", now)
    if gone:
        closed += _close(db, [Notification.id.in_(gone)], "not_applicable", now)

    # 2) المرسَل إليه سابقاً بالعتبة نفسها لا يُعاد
    entity_ids = [c.entity_id for c in candidates]
    existing = set()
    for chunk in _chunks(entity_ids, 500):
        existing |= set(db.execute(select(Notification.user_id, Notification.kind, Notification.entity_id,
                                          Notification.threshold_days, Notification.due_date)
                                   .where(Notification.entity_id.in_(chunk))).all())
    created = 0
    for c in candidates:
        for uid in by_kind.get(c.kind, []):
            key = (uid, c.kind, c.entity_id, c.level, c.due_date)
            if key in existing:
                continue
            # عتبة أقرب تُغلق الأبعد لنفس المستخدم والكيان ودورة الانتهاء
            closed += _close(db, [Notification.user_id == uid, Notification.entity_id == c.entity_id,
                                  Notification.due_date == c.due_date, Notification.threshold_days > c.level],
                             "superseded", now)
            db.add(Notification(user_id=uid, kind=c.kind, entity_type=c.entity_type, entity_id=c.entity_id,
                                company_id=c.company_id, threshold_days=c.level, due_date=c.due_date,
                                title=c.title, body=c.body, run_id=run.id, created_at=now))
            existing.add(key)
            created += 1
    db.flush()
    run.scanned_documents, run.scanned_certificates = n_docs, n_certs
    run.created_count, run.closed_count = created, closed
    run.status, run.finished_at = "succeeded", utcnow()
    audit.record(db, "alerts.run", actor=user, actor_username=None if user else "system",
                 entity_type="alert_run", entity_id=run.id, ctx=ctx,
                 details={"trigger": trigger, "run_date": today.isoformat(), "thresholds": thresholds,
                          "scanned_documents": n_docs, "scanned_certificates": n_certs,
                          "created": created, "closed": closed})
    db.commit()
    return run


def _still_exists_with_other_due(db: Session, entity_id: uuid.UUID, due: date) -> bool:
    """هل ما زال الكيان قائماً ومنطبقاً بتاريخ انتهاء آخر (تجديد خارج نطاق العتبات)؟"""
    d = db.get(CompanyDocument, entity_id)
    if d is not None:
        return (d.deleted_at is None and d.verification_status == "verified" and d.expiry_date is not None
                and d.expiry_date != due)
    cert = db.get(Certificate, entity_id)
    return cert is not None and cert.status == "issued" and cert.expiry_date != due


def _chunks(seq: list, n: int):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def record_failure(db: Session, *, trigger: str, user: User | None, error: str, today: date | None = None) -> None:
    db.rollback()
    run = AlertRun(run_date=today or today_local(), trigger=trigger, triggered_by=getattr(user, "id", None),
                   status="failed", started_at=utcnow(), finished_at=utcnow(), error=error[:1000])
    db.add(run)
    db.flush()
    audit.record(db, "alerts.run", actor=user, actor_username=None if user else "system", outcome="failure",
                 entity_type="alert_run", entity_id=run.id, details={"trigger": trigger, "error": error[:300]})
    db.commit()


def last_run(db: Session) -> AlertRun | None:
    return db.scalars(select(AlertRun).order_by(AlertRun.started_at.desc())).first()


def scheduled_ran_today(db: Session, today: date) -> bool:
    return db.scalar(select(AlertRun.id).where(and_(AlertRun.run_date == today, AlertRun.trigger == "scheduled",
                                                    AlertRun.status == "succeeded")).limit(1)) is not None
