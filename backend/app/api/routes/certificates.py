from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import _load_user, request_ctx, require
from app.api.schemas_certificate import (CertificateEventOut, CertificateOut, CertificatePage, CertificateSummary,
                                         IssueIn, ReasonIn, VerificationOut)
from app.core.time import today_local, utcnow
from app.db.session import get_db
from app.models import Certificate, RegistrationRequest, User
from app.services import audit
from app.services import certificates as certsvc
from app.services import workflow as wf
from app.services.settings_store import get_value
from app.storage import get_storage

router = APIRouter(prefix="/certificates", tags=["الشهادات"])
verify_router = APIRouter(prefix="/verify", tags=["التحقق من الشهادات"])
STALE = "عدّل مستخدم آخر هذه الشهادة بعد أن فتحتها؛ أعد تحميلها ثم أعد المحاولة"


def _get(db: Session, cid: uuid.UUID) -> Certificate:
    c = db.get(Certificate, cid)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الشهادة غير موجودة")
    return c


def _wf_error(e: wf.WorkflowError) -> HTTPException:
    return HTTPException(e.status_code, {"message": e.message, "problems": e.problems} if e.problems else e.message)


def _decorate(o: CertificateSummary, c: Certificate) -> None:
    today = today_local()
    o.display_status = certsvc.display_status(c, today)
    o.display_status_ar = certsvc.STATUS_LABELS_AR[o.display_status]
    o.days_left = (c.expiry_date - today).days if c.status == "issued" else None


def out(c: Certificate, user: User) -> CertificateOut:
    o = CertificateOut.model_validate(c)
    _decorate(o, c)
    o.events = [CertificateEventOut.model_validate(e).model_copy(
        update={"type_ar": certsvc.EVENT_LABELS_AR[e.type]}) for e in c.events]
    perms = user.permission_codes
    acts = []
    if "certificates.download" in perms:
        acts.append("download")
    if c.status == "issued" and "certificates.revoke" in perms:
        acts.append("revoke")
        if "certificates.issue" in perms and o.display_status == "valid":
            acts.append("replace")
    o.allowed_actions = acts
    return o


def _commit_or_cleanup(db: Session, keys: list[str], fn):
    """ينفذ fn ثم يحفظ المعاملة؛ عند أي فشل تُحذف ملفات PDF التي كُتبت ولم تُسجَّل."""
    try:
        result = fn()
        db.commit()
        return result
    except BaseException:
        db.rollback()
        for k in keys:
            get_storage().delete_orphan(k)
        raise


# ---------- الإصدار ----------

@router.post("", response_model=CertificateOut, status_code=201)
def issue_certificate(body: IssueIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(require("certificates.issue"))):
    req = db.get(RegistrationRequest, body.request_id)
    if req is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الطلب غير موجود")
    if body.version != req.version:
        raise HTTPException(status.HTTP_409_CONFLICT, "عدّل مستخدم آخر هذا الطلب بعد أن فتحته؛ أعد تحميله")
    try:
        t = wf.check_action(db, req, user, "issue_certificate")
    except wf.WorkflowError as e:
        raise _wf_error(e) from None
    keys: list[str] = []

    def work() -> Certificate:
        cert = certsvc.issue(db, req, user, keys)
        from_status = req.status
        req.status = t.to_status
        details = {"certificate_id": str(cert.id), "serial_no": cert.serial_no,
                   "expiry_date": cert.expiry_date.isoformat(), "unassigned": str(req.assigned_to) if req.assigned_to else None}
        req.assigned_to = None
        req.updated_by, req.updated_at = user.id, utcnow()
        wf.add_event(db, req, user, "issue_certificate", t.duty, from_status=from_status, to_status=req.status,
                     details=details)
        audit.record(db, "certificate.issue", actor=user, entity_type="certificate", entity_id=cert.id,
                     details={"serial_no": cert.serial_no, "request_no": req.request_no,
                              "company_id": str(cert.company_id), "issue_date": cert.issue_date.isoformat(),
                              "expiry_date": cert.expiry_date.isoformat(), "validity_months": cert.validity_months,
                              "pdf_sha256": cert.pdf_sha256}, ctx=request_ctx(request))
        return cert

    try:
        cert = _commit_or_cleanup(db, keys, work)
    except wf.WorkflowError as e:
        raise _wf_error(e) from None
    db.refresh(cert)
    return out(cert, user)


# ---------- القراءة ----------

@router.get("", response_model=CertificatePage)
def list_certificates(company_id: uuid.UUID | None = None, request_id: uuid.UUID | None = None,
                      status_: str | None = Query(None, alias="status", pattern="^(valid|expired|revoked|replaced)$"),
                      q: str | None = Query(None, max_length=200),
                      expiring_within_days: int | None = Query(None, ge=0, le=3650),
                      page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                      db: Session = Depends(get_db), user: User = Depends(require("certificates.view"))):
    today = today_local()
    conds = []
    if company_id:
        conds.append(Certificate.company_id == company_id)
    if request_id:
        conds.append(Certificate.request_id == request_id)
    if status_ == "valid":
        conds += [Certificate.status == "issued", Certificate.expiry_date >= today]
    elif status_ == "expired":
        conds += [Certificate.status == "issued", Certificate.expiry_date < today]
    elif status_:
        conds.append(Certificate.status == status_)
    if expiring_within_days is not None:
        conds += [Certificate.status == "issued", Certificate.expiry_date >= today,
                  Certificate.expiry_date <= today + timedelta(days=expiring_within_days)]
    if q and q.strip():
        term = q.strip()
        conds.append(or_(Certificate.serial_no.ilike(f"%{term}%"),
                         Certificate.company_name_snapshot.ilike(f"%{term}%"),
                         Certificate.file_no_snapshot.ilike(f"%{term}%")))
    total = db.scalar(select(func.count(Certificate.id)).where(*conds)) or 0
    rows = db.scalars(select(Certificate).where(*conds).order_by(Certificate.issued_at.desc(), Certificate.id)
                      .offset((page - 1) * page_size).limit(page_size))
    items = []
    for c in rows:
        s = CertificateSummary.model_validate(c)
        _decorate(s, c)
        items.append(s)
    return CertificatePage(items=items, total=total, page=page, page_size=page_size)


@router.get("/{certificate_id}", response_model=CertificateOut)
def get_certificate(certificate_id: uuid.UUID, db: Session = Depends(get_db),
                    user: User = Depends(require("certificates.view"))):
    return out(_get(db, certificate_id), user)


@router.get("/{certificate_id}/pdf")
def download_pdf(certificate_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require("certificates.download"))):
    cert = _get(db, certificate_id)
    data = get_storage().get(cert.pdf_storage_key)
    if hashlib.sha256(data).hexdigest() != cert.pdf_sha256:
        audit.record(db, "certificate.integrity_failure", actor=user, entity_type="certificate", entity_id=cert.id,
                     outcome="failure", details={"serial_no": cert.serial_no}, ctx=request_ctx(request))
        db.commit()
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            "ملف الشهادة لا يطابق بصمته المسجلة؛ أُبلغ مدير النظام عبر سجل التدقيق")
    certsvc.add_event(db, cert, "downloaded", user)
    audit.record(db, "certificate.download", actor=user, entity_type="certificate", entity_id=cert.id,
                 details={"serial_no": cert.serial_no}, ctx=request_ctx(request))
    db.commit()
    safe_ascii = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in cert.serial_no if ch.isascii())
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="certificate-{safe_ascii or cert.id}.pdf"',
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
        "Content-Security-Policy": "sandbox", "X-Certificate-SHA256": cert.pdf_sha256})


# ---------- الإلغاء والاستبدال ----------

@router.post("/{certificate_id}/revoke", response_model=CertificateOut)
def revoke_certificate(certificate_id: uuid.UUID, body: ReasonIn, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require("certificates.revoke"))):
    cert = _get(db, certificate_id)
    if body.version != cert.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)
    try:
        certsvc.revoke(db, cert, user, body.reason)
    except wf.WorkflowError as e:
        raise _wf_error(e) from None
    req = db.get(RegistrationRequest, cert.request_id)
    wf.add_event(db, req, user, "revoke_certificate", "revoke", from_status=req.status, to_status=req.status,
                 comment=body.reason, details={"serial_no": cert.serial_no})
    audit.record(db, "certificate.revoke", actor=user, entity_type="certificate", entity_id=cert.id,
                 details={"serial_no": cert.serial_no, "reason": body.reason}, ctx=request_ctx(request))
    db.commit()
    return out(cert, user)


@router.post("/{certificate_id}/replace", response_model=CertificateOut, status_code=201)
def replace_certificate(certificate_id: uuid.UUID, body: ReasonIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(require("certificates.revoke", "certificates.issue"))):
    old = _get(db, certificate_id)
    if body.version != old.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)
    keys: list[str] = []

    def work() -> Certificate:
        new = certsvc.replace(db, old, user, body.reason, keys)
        req = db.get(RegistrationRequest, old.request_id)
        wf.add_event(db, req, user, "replace_certificate", "issue", from_status=req.status, to_status=req.status,
                     comment=body.reason, details={"old": old.serial_no, "new": new.serial_no})
        audit.record(db, "certificate.replace", actor=user, entity_type="certificate", entity_id=new.id,
                     details={"old_id": str(old.id), "old_serial_no": old.serial_no, "new_serial_no": new.serial_no,
                              "reason": body.reason, "expiry_date": new.expiry_date.isoformat(),
                              "pdf_sha256": new.pdf_sha256}, ctx=request_ctx(request))
        return new

    try:
        new = _commit_or_cleanup(db, keys, work)
    except wf.WorkflowError as e:
        raise _wf_error(e) from None
    db.refresh(new)
    return out(new, user)


# ---------- التحقق عبر QR ----------

@verify_router.get("/{token}", response_model=VerificationOut)
def verify(token: str, request: Request, db: Session = Depends(get_db)):
    """نطاقه قرار إداري (certificate.verification_scope): لمستخدمي المنظومة فقط افتراضياً."""
    user = None
    if get_value(db, "certificate.verification_scope") != "anonymous":
        user = _load_user(request, db)
    if not 20 <= len(token) <= 100:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "رمز التحقق غير صحيح")
    cert = db.scalar(select(Certificate).where(Certificate.verify_token_sha256 == certsvc.hash_token(token)))
    if cert is None:
        audit.record(db, "certificate.verify", actor=user, outcome="failure", details={"reason": "unknown_token"},
                     ctx=request_ctx(request))
        db.commit()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "لا توجد شهادة بهذا الرمز")
    st = certsvc.display_status(cert)
    replaced_by = db.get(Certificate, cert.replaced_by_id).serial_no if cert.replaced_by_id else None
    certsvc.add_event(db, cert, "verified", user, details={"result": st})
    audit.record(db, "certificate.verify", actor=user, entity_type="certificate", entity_id=cert.id,
                 details={"serial_no": cert.serial_no, "result": st}, ctx=request_ctx(request))
    db.commit()
    return VerificationOut(serial_no=cert.serial_no, company_name=cert.company_name_snapshot,
                           issue_date=cert.issue_date, expiry_date=cert.expiry_date, status=st,
                           status_ar=certsvc.STATUS_LABELS_AR[st], replaced_by_serial_no=replaced_by)
