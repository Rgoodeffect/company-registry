"""آلة حالات طلب التسجيل وفصل المهام على مستوى الطلب الواحد.

جديد → قيد المراجعة → (نواقص ⇄ قيد المراجعة) → مستوفٍ → معتمد → شهادة صادرة
             ↘ مرفوض                    ↘ مرفوض (أو إعادة للمراجعة)
أي حالة نشطة → موقوف → عودة إلى الحالة السابقة بقرار موثق
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.time import today_local, utcnow
from app.models import (CategoryDocumentRequirement, Company, CompanyDocument, DuplicateCandidate,
                        RegistrationRequest, RequestChecklistItem, RequestSequence, User, WorkflowEvent)
from app.models.request import ACTIVE_STATUSES
from app.services import documents as docsvc
from app.services.settings_store import expiring_window_days, get_value

STATUS_LABELS_AR = {
    "new": "جديد", "under_review": "قيد المراجعة", "deficient": "نواقص", "complete": "مستوفٍ",
    "approved": "معتمد", "rejected": "مرفوض", "suspended": "موقوف", "certificate_issued": "شهادة صادرة",
}
ACTION_LABELS_AR = {
    "create": "إنشاء الطلب", "submit": "إحالة للمراجعة", "mark_deficient": "تسجيل نواقص",
    "mark_complete": "مستوفٍ", "return_to_review": "إعادة للمراجعة", "approve": "اعتماد", "reject": "رفض",
    "suspend": "إيقاف", "resume": "استئناف", "assign": "إسناد", "checklist": "تحديث قائمة التحقق",
    "update": "تعديل", "issue_certificate": "إصدار الشهادة", "replace_certificate": "استبدال الشهادة",
    "revoke_certificate": "إلغاء الشهادة",
}
DOC_OK = ("valid", "expiring_soon")


@dataclass(frozen=True)
class Transition:
    action: str
    from_status: str
    to_status: str | None  # None = يعود إلى suspended_from
    perm: str
    duty: str
    comment_required: bool = False


TRANSITIONS: list[Transition] = [
    Transition("submit", "new", "under_review", "requests.create", "create"),
    Transition("submit", "deficient", "under_review", "requests.create", "create"),
    Transition("mark_deficient", "under_review", "deficient", "requests.review", "review", True),
    Transition("mark_complete", "under_review", "complete", "requests.review", "review"),
    Transition("reject", "under_review", "rejected", "requests.review", "review", True),
    Transition("return_to_review", "complete", "under_review", "requests.approve", "approve", True),
    Transition("approve", "complete", "approved", "requests.approve", "approve"),
    Transition("reject", "complete", "rejected", "requests.approve", "approve", True),
    # التنفيذ عبر POST /api/certificates لأنه ينشئ الشهادة وملفها في المعاملة نفسها
    Transition("issue_certificate", "approved", "certificate_issued", "certificates.issue", "issue"),
    *[Transition("suspend", s, "suspended", "requests.suspend", "manage", True)
      for s in ACTIVE_STATUSES if s != "suspended"],
    Transition("resume", "suspended", None, "requests.suspend", "manage", True),
]
ACTIONS = sorted({t.action for t in TRANSITIONS})

# من أدّى مهمة من المجموعة اليمنى على الطلب لا يؤدي المهمة اليسرى عليه
CONFLICTS: dict[str, set[str]] = {
    "create": {"review", "approve"},
    "review": {"create"},
    "approve": {"create", "review"},
    "issue": {"approve"},  # من اعتمد لا يصدر الشهادة ولا يستبدلها
}
STAGE_DUTY = {"new": "create", "deficient": "create", "under_review": "review", "complete": "approve",
              "approved": "issue"}
STAGE_PERMISSION = {"review": "requests.review", "approve": "requests.approve", "issue": "certificates.issue"}


class WorkflowError(Exception):
    def __init__(self, status_code: int, message: str, problems: list[str] | None = None):
        super().__init__(message)
        self.status_code, self.message, self.problems = status_code, message, problems or []


def find_transition(action: str, from_status: str) -> Transition | None:
    return next((t for t in TRANSITIONS if t.action == action and t.from_status == from_status), None)


def separation_enforced(db: Session) -> bool:
    return bool(get_value(db, "workflow.enforce_separation_of_duties"))


def duties_of(req: RegistrationRequest, user_id) -> set[str]:
    return {e.duty for e in req.events if e.actor_id == user_id}


def separation_problem(db: Session, req: RegistrationRequest, user: User, duty: str, *,
                       third_person: bool = False) -> str | None:
    if duty not in CONFLICTS or not separation_enforced(db):
        return None
    done = duties_of(req, user.id) & CONFLICTS[duty]
    if not done:
        return None
    labels = {"create": "الإدخال", "review": "المراجعة", "approve": "الاعتماد", "issue": "الإصدار"}
    what = "، ".join(labels[d] for d in sorted(done))
    if third_person:
        return f"فصل المهام: لا يجوز إسناد الطلب إلى هذا المستخدم لأنه تولى {what} فيه"
    return f"فصل المهام: لا يجوز لك هذا الإجراء لأنك توليت {what} في هذا الطلب"


def assignment_problem(req: RegistrationRequest, user: User, duty: str) -> str | None:
    if duty in STAGE_PERMISSION and req.assigned_to and req.assigned_to != user.id:
        return "الطلب مسند إلى موظف آخر"
    return None


def check_action(db: Session, req: RegistrationRequest, user: User, action: str) -> Transition:
    t = find_transition(action, req.status)
    if t is None:
        raise WorkflowError(409, f"لا يمكن «{ACTION_LABELS_AR.get(action, action)}» والطلب في حالة "
                                 f"«{STATUS_LABELS_AR[req.status]}»")
    if t.perm not in user.permission_codes:
        raise WorkflowError(403, "لا تملك صلاحية تنفيذ هذا الإجراء")
    for problem in (assignment_problem(req, user, t.duty), separation_problem(db, req, user, t.duty)):
        if problem:
            raise WorkflowError(403, problem)
    return t


def allowed_actions(db: Session, req: RegistrationRequest, user: User) -> list[str]:
    out = []
    for action in ACTIONS:
        try:
            check_action(db, req, user, action)
            out.append(action)
        except WorkflowError:
            pass
    return out


# ---------- الشروط المسبقة ----------

def checklist_document_status(db: Session, req: RegistrationRequest, today: date | None = None) -> dict:
    """حالة المستند الفعلية لكل بند مرتبط بنوع مستند، الآن."""
    today = today or today_local()
    window = expiring_window_days(db)
    type_ids = [i.document_type_id for i in req.checklist if i.document_type_id]
    docs = {d.document_type_id: d for d in db.scalars(select(CompanyDocument).where(
        CompanyDocument.company_id == req.company_id, CompanyDocument.deleted_at.is_(None),
        CompanyDocument.document_type_id.in_(type_ids)))} if type_ids else {}
    return {tid: (docs.get(tid), docsvc.compute_status(docs.get(tid), today, window)) for tid in type_ids}


def readiness_problems(db: Session, req: RegistrationRequest) -> list[str]:
    """ما يمنع اعتبار الطلب مستوفياً أو اعتماده. لا قرار قانوني هنا: فقط اكتمال البيانات المطلوبة إدارياً."""
    problems = []
    company = db.get(Company, req.company_id)
    if company is None or company.deleted_at is not None:
        return ["الشركة محذوفة"]
    if company.record_status != "verified":
        problems.append("بيانات الشركة لم تُعتمد بعد من مراجع البيانات")
    open_dups = db.scalar(select(func.count(DuplicateCandidate.id)).where(
        DuplicateCandidate.status == "open",
        or_(DuplicateCandidate.company_a_id == company.id, DuplicateCandidate.company_b_id == company.id)))
    if open_dups:
        problems.append(f"للشركة {open_dups} اشتباه تكرار مفتوح")
    if not req.checklist:
        problems.append("قائمة التحقق فارغة: يجب أن تحدد الإدارة المستندات المطلوبة لتصنيف الشركة، "
                        "أو يضيف المراجع بنوداً")
    statuses = checklist_document_status(db, req)
    for item in req.checklist:
        if not item.is_mandatory:
            continue
        if not item.is_satisfied:
            problems.append(f"بند غير مستوفٍ: {item.label}")
        elif item.document_type_id:
            _, st = statuses[item.document_type_id]
            if st not in DOC_OK:
                problems.append(f"المستند «{item.label}» حالته الآن «{docsvc.STATUS_LABELS_AR[st]}»")
    return problems


# ---------- قائمة التحقق ----------

def sync_checklist(db: Session, req: RegistrationRequest) -> list[str]:
    """يضيف بنود المتطلبات الناقصة من تصنيفات الشركة الحالية. لا يحذف بنداً أبداً."""
    company = db.get(Company, req.company_id)
    cat_ids = [c.id for c in company.categories]
    if not cat_ids:
        return []
    reqs: dict = {}
    for r in db.scalars(select(CategoryDocumentRequirement).where(
            CategoryDocumentRequirement.category_id.in_(cat_ids))):
        cur = reqs.get(r.document_type_id)
        reqs[r.document_type_id] = (r.document_type, (cur[1] if cur else False) or r.is_mandatory)
    have = {i.document_type_id: i for i in req.checklist if i.document_type_id}
    added = []
    pos = max((i.position for i in req.checklist), default=0)
    for tid, (dtype, mandatory) in sorted(reqs.items(), key=lambda kv: (kv[1][0].sort_order, kv[1][0].name_ar)):
        if tid in have:
            if mandatory and not have[tid].is_mandatory:
                have[tid].is_mandatory = True  # صار إلزامياً بقرار إداري لاحق
            continue
        pos += 10
        req.checklist.append(RequestChecklistItem(document_type_id=tid, label=dtype.name_ar, is_mandatory=mandatory,
                                                  origin="requirement", position=pos))
        added.append(dtype.name_ar)
    return added


# ---------- الأرقام والسجل ----------

def next_request_no(db: Session) -> str:
    """REQ-<السنة>-<تسلسل 6 أرقام>. صيغة داخلية للتتبع، قابلة للتغيير بقرار إداري."""
    year = today_local().year
    ins = (pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert)(RequestSequence)
    db.execute(ins.values(year=year, last_value=0).on_conflict_do_nothing(index_elements=["year"]))
    seq = db.scalars(select(RequestSequence).where(RequestSequence.year == year).with_for_update()).one()
    seq.last_value += 1
    db.flush()
    return f"REQ-{year}-{seq.last_value:06d}"


def add_event(db: Session, req: RegistrationRequest, user: User, action: str, duty: str, *, from_status=None,
              to_status=None, comment: str | None = None, details: dict | None = None) -> WorkflowEvent:
    ev = WorkflowEvent(request_id=req.id, action=action, duty=duty, from_status=from_status, to_status=to_status,
                       actor_id=user.id, actor_username=user.username, comment=comment, details=details, at=utcnow())
    db.add(ev)
    db.flush()
    db.expire(req, ["events"])
    return ev
