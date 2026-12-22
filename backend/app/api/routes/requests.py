from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.deps import request_ctx, require
from app.api.schemas_request import (ActionIn, AssignIn, ChecklistAdd, ChecklistItemOut, ChecklistUpdate,
                                     RequestCreate, RequestOut, RequestPage, RequestSummary, RequestUpdate)
from app.core.time import utcnow
from app.db.session import get_db
from app.models import Certificate, Company, RegistrationRequest, RequestChecklistItem, User
from app.models.request import ACTIVE_STATUSES
from app.services import audit
from app.services import certificates as certsvc
from app.services import documents as docsvc
from app.services import workflow as wf

router = APIRouter(prefix="/requests", tags=["طلبات التسجيل"])
STALE = "عدّل مستخدم آخر هذا الطلب بعد أن فتحته؛ أعد تحميله ثم أعد المحاولة"


def _get(db: Session, rid: uuid.UUID) -> RegistrationRequest:
    r = db.get(RegistrationRequest, rid)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الطلب غير موجود")
    return r


def _check_version(req: RegistrationRequest, v: int) -> None:
    if v != req.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)


def _commit(db: Session) -> None:
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, STALE) from None
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "للشركة طلب نشط آخر") from None


def _wf_error(e: wf.WorkflowError) -> HTTPException:
    detail = {"message": e.message, "problems": e.problems} if e.problems else e.message
    return HTTPException(e.status_code, detail)


def _summary(db: Session, r: RegistrationRequest, names: dict | None = None) -> dict:
    name = (names or {}).get(r.company_id) or db.get(Company, r.company_id).legal_name
    assignee = db.get(User, r.assigned_to) if r.assigned_to else None
    return {"company_name": name, "status_ar": wf.STATUS_LABELS_AR[r.status],
            "assigned_to_username": assignee.username if assignee else None,
            "assigned_to_name": assignee.full_name if assignee else None}


def out(db: Session, r: RegistrationRequest, user: User) -> RequestOut:
    o = RequestOut.model_validate(r)
    for k, v in _summary(db, r).items():
        setattr(o, k, v)
    statuses = wf.checklist_document_status(db, r)
    items = []
    for item in r.checklist:
        io = ChecklistItemOut.model_validate(item)
        if item.document_type_id:
            d, st = statuses[item.document_type_id]
            io.document_id, io.document_status, io.document_status_ar = (d.id if d else None), st, \
                docsvc.STATUS_LABELS_AR[st]
        items.append(io)
    o.checklist = items
    o.allowed_actions = wf.allowed_actions(db, r, user)
    if r.status in ("under_review", "complete"):
        o.readiness_problems = wf.readiness_problems(db, r)
    elif r.status == "approved":
        o.readiness_problems = certsvc.issuance_problems(db, r)
    else:
        o.readiness_problems = []
    o.certificates = [{"id": c.id, "serial_no": c.serial_no, "status": certsvc.display_status(c),
                       "status_ar": certsvc.STATUS_LABELS_AR[certsvc.display_status(c)]}
                      for c in db.scalars(select(Certificate).where(Certificate.request_id == r.id)
                                          .order_by(Certificate.issued_at))]
    o.separation_enforced = wf.separation_enforced(db)
    return o


def _touch(req: RegistrationRequest, user: User) -> None:
    req.updated_by = user.id
    req.updated_at = utcnow()  # يرفع رقم النسخة أيضاً (قفل تفاؤلي)


# ---------- الإنشاء والقراءة ----------

@router.post("", response_model=RequestOut, status_code=201)
def create_request(body: RequestCreate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require("requests.create"))):
    company = db.get(Company, body.company_id)
    if company is None or company.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الشركة غير موجودة")
    if db.scalar(select(RegistrationRequest.id).where(RegistrationRequest.company_id == company.id,
                                                      RegistrationRequest.status.in_(ACTIVE_STATUSES))):
        raise HTTPException(status.HTTP_409_CONFLICT, "للشركة طلب نشط آخر")
    req = RegistrationRequest(request_no=wf.next_request_no(db), company_id=company.id,
                              request_type=body.request_type, notes=body.notes, status="new",
                              created_by=user.id, updated_by=user.id)
    db.add(req)
    db.flush()
    added = wf.sync_checklist(db, req)
    wf.add_event(db, req, user, "create", "create", to_status="new", details={"checklist_added": added})
    audit.record(db, "request.create", actor=user, entity_type="registration_request", entity_id=req.id,
                 details={"request_no": req.request_no, "company_id": str(company.id), "type": req.request_type},
                 ctx=request_ctx(request))
    _commit(db)
    return out(db, req, user)


@router.get("", response_model=RequestPage)
def list_requests(status_: str | None = Query(None, alias="status", pattern="^(" + "|".join(wf.STATUS_LABELS_AR) + ")$"),
                  company_id: uuid.UUID | None = None, assigned_to_me: bool = False, unassigned: bool = False,
                  page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                  db: Session = Depends(get_db), user: User = Depends(require("requests.view"))):
    conds = []
    if status_:
        conds.append(RegistrationRequest.status == status_)
    if company_id:
        conds.append(RegistrationRequest.company_id == company_id)
    if assigned_to_me:
        conds.append(RegistrationRequest.assigned_to == user.id)
    if unassigned:
        conds.append(RegistrationRequest.assigned_to.is_(None))
    total = db.scalar(select(func.count(RegistrationRequest.id)).where(*conds)) or 0
    rows = list(db.scalars(select(RegistrationRequest).where(*conds)
                           .order_by(RegistrationRequest.updated_at.desc(), RegistrationRequest.id)
                           .offset((page - 1) * page_size).limit(page_size)))
    names = dict(db.execute(select(Company.id, Company.legal_name)
                            .where(Company.id.in_({r.company_id for r in rows}))).all()) if rows else {}
    items = []
    for r in rows:
        s = RequestSummary.model_validate(r)
        for k, v in _summary(db, r, names).items():
            setattr(s, k, v)
        items.append(s)
    return RequestPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/{request_id}", response_model=RequestOut)
def get_request(request_id: uuid.UUID, db: Session = Depends(get_db),
                user: User = Depends(require("requests.view"))):
    return out(db, _get(db, request_id), user)


@router.patch("/{request_id}", response_model=RequestOut)
def update_request(request_id: uuid.UUID, body: RequestUpdate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require("requests.create"))):
    req = _get(db, request_id)
    _check_version(req, body.version)
    if req.status not in ("new", "deficient"):
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يُعدَّل الطلب إلا وهو «جديد» أو «نواقص»")
    problem = wf.separation_problem(db, req, user, "create")
    if problem:
        raise HTTPException(status.HTTP_403_FORBIDDEN, problem)
    before = req.notes
    req.notes = body.notes
    req.updated_by = user.id
    wf.add_event(db, req, user, "update", "create", from_status=req.status, to_status=req.status,
                 details={"notes": {"from": before, "to": body.notes}})
    audit.record(db, "request.update", actor=user, entity_type="registration_request", entity_id=req.id,
                 details={"notes": {"from": before, "to": body.notes}}, ctx=request_ctx(request))
    _commit(db)
    return out(db, req, user)


# ---------- الانتقالات ----------

@router.post("/{request_id}/actions/{action}", response_model=RequestOut)
def do_action(request_id: uuid.UUID, action: str, body: ActionIn, request: Request, db: Session = Depends(get_db),
              user: User = Depends(require("requests.view"))):
    if action not in wf.ACTIONS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "إجراء غير معروف")
    if action == "issue_certificate":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "يُصدر الطلب عبر POST /api/certificates")
    req = _get(db, request_id)
    _check_version(req, body.version)
    try:
        t = wf.check_action(db, req, user, action)
    except wf.WorkflowError as e:
        raise _wf_error(e) from None
    if t.comment_required and not (body.comment and len(body.comment) >= 3):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "هذا الإجراء يتطلب تعليلاً مكتوباً")
    details: dict = {}
    if action == "submit":
        company = db.get(Company, req.company_id)
        if company is None or company.deleted_at is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "الشركة محذوفة")
        details["checklist_added"] = wf.sync_checklist(db, req)
        req.submitted_at = utcnow()
    if action in ("mark_complete", "approve"):
        problems = wf.readiness_problems(db, req)
        if problems:
            raise HTTPException(status.HTTP_409_CONFLICT, {"message": "الطلب غير مستوفٍ للشروط", "problems": problems})
        details["checklist"] = [{"label": i.label, "satisfied": i.is_satisfied, "mandatory": i.is_mandatory}
                                for i in req.checklist]
    from_status = req.status
    to_status = t.to_status or req.suspended_from
    if action == "suspend":
        req.suspended_from = from_status
    elif action == "resume":
        req.suspended_from = None
    req.status = to_status
    if to_status in ("approved", "rejected"):
        req.decided_at, req.decision_note = utcnow(), body.comment
    # بانتقال الطلب إلى مرحلة لها دور مختلف يُلغى الإسناد السابق
    if wf.STAGE_DUTY.get(to_status) != wf.STAGE_DUTY.get(from_status) and action not in ("suspend", "resume"):
        details["unassigned"] = str(req.assigned_to) if req.assigned_to else None
        req.assigned_to = None
    _touch(req, user)
    wf.add_event(db, req, user, action, t.duty, from_status=from_status, to_status=to_status, comment=body.comment,
                 details=details or None)
    audit.record(db, f"request.{action}", actor=user, entity_type="registration_request", entity_id=req.id,
                 details={"from": from_status, "to": to_status, "comment": body.comment, **details},
                 ctx=request_ctx(request))
    _commit(db)
    return out(db, req, user)


@router.post("/{request_id}/assign", response_model=RequestOut)
def assign(request_id: uuid.UUID, body: AssignIn, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require("requests.assign"))):
    req = _get(db, request_id)
    _check_version(req, body.version)
    duty = wf.STAGE_DUTY.get(req.status)
    if duty not in wf.STAGE_PERMISSION and body.user_id is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "يُسند الطلب في مرحلة المراجعة أو الاعتماد أو الإصدار فقط")
    if body.user_id is not None:
        target = db.get(User, body.user_id)
        perm = wf.STAGE_PERMISSION[duty]
        if target is None or not target.is_active or target.deleted_at is not None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "المستخدم غير موجود أو معطّل")
        if perm not in target.permission_codes:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "المستخدم لا يملك صلاحية هذه المرحلة")
        problem = wf.separation_problem(db, req, target, duty, third_person=True)
        if problem:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    before = req.assigned_to
    req.assigned_to = body.user_id
    _touch(req, user)
    wf.add_event(db, req, user, "assign", "manage", from_status=req.status, to_status=req.status,
                 details={"from": str(before) if before else None, "to": str(body.user_id) if body.user_id else None})
    audit.record(db, "request.assign", actor=user, entity_type="registration_request", entity_id=req.id,
                 details={"from": str(before) if before else None, "to": str(body.user_id) if body.user_id else None},
                 ctx=request_ctx(request))
    _commit(db)
    return out(db, req, user)


# ---------- قائمة التحقق ----------

def _check_review_edit(db: Session, req: RegistrationRequest, user: User, version: int) -> None:
    _check_version(req, version)
    if req.status != "under_review":
        raise HTTPException(status.HTTP_409_CONFLICT, "تُحدَّث قائمة التحقق والطلب «قيد المراجعة» فقط")
    for problem in (wf.assignment_problem(req, user, "review"), wf.separation_problem(db, req, user, "review")):
        if problem:
            raise HTTPException(status.HTTP_403_FORBIDDEN, problem)


@router.post("/{request_id}/checklist", response_model=RequestOut, status_code=201)
def add_item(request_id: uuid.UUID, body: ChecklistAdd, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require("requests.review"))):
    req = _get(db, request_id)
    _check_review_edit(db, req, user, body.version)
    pos = max((i.position for i in req.checklist), default=0) + 10
    item = RequestChecklistItem(label=body.label.strip(), is_mandatory=body.is_mandatory, origin="custom",
                                position=pos)
    req.checklist.append(item)
    _touch(req, user)
    db.flush()
    wf.add_event(db, req, user, "checklist", "review", from_status=req.status, to_status=req.status,
                 details={"added": body.label, "mandatory": body.is_mandatory})
    audit.record(db, "request.checklist_add", actor=user, entity_type="registration_request", entity_id=req.id,
                 details={"item_id": str(item.id), "label": body.label}, ctx=request_ctx(request))
    _commit(db)
    return out(db, req, user)


@router.patch("/{request_id}/checklist/{item_id}", response_model=RequestOut)
def update_item(request_id: uuid.UUID, item_id: uuid.UUID, body: ChecklistUpdate, request: Request,
                db: Session = Depends(get_db), user: User = Depends(require("requests.review"))):
    req = _get(db, request_id)
    _check_review_edit(db, req, user, body.version)
    item = next((i for i in req.checklist if i.id == item_id), None)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "البند غير موجود")
    if body.is_satisfied and item.document_type_id:
        _, st = wf.checklist_document_status(db, req)[item.document_type_id]
        if st not in wf.DOC_OK:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"لا يُعتبر البند مستوفياً: حالة المستند «{docsvc.STATUS_LABELS_AR[st]}»")
    if not body.is_satisfied and not (body.note and len(body.note.strip()) >= 3) and item.is_satisfied:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "إلغاء استيفاء بند يتطلب ملاحظة")
    before = item.is_satisfied
    item.is_satisfied, item.note = body.is_satisfied, body.note
    item.checked_by, item.checked_at = user.id, utcnow()
    _touch(req, user)
    wf.add_event(db, req, user, "checklist", "review", from_status=req.status, to_status=req.status,
                 details={"item": item.label, "from": before, "to": body.is_satisfied, "note": body.note})
    audit.record(db, "request.checklist_update", actor=user, entity_type="registration_request", entity_id=req.id,
                 details={"item_id": str(item.id), "from": before, "to": body.is_satisfied, "note": body.note},
                 ctx=request_ctx(request))
    _commit(db)
    return out(db, req, user)
