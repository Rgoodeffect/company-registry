from __future__ import annotations

import hashlib
import uuid
from datetime import date, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.deps import request_ctx, require
from app.api.schemas_document import (CompanyDocuments, DeleteDocIn, DocumentMeta, DocumentOut, DocumentPage,
                                      DocumentUpdate, RejectDocIn, RequirementStatus, VerifyDocIn)
from app.core.config import get_settings
from app.core.time import today_local, utcnow
from app.db.session import get_db
from app.models import (CategoryDocumentRequirement, Company, CompanyDocument, DocumentType, DocumentVersion, User)
from app.services import audit, clamav, filecheck
from app.services import documents as svc
from app.services.settings_store import expiring_window_days, get_value
from app.storage import get_storage

router = APIRouter(tags=["المستندات"])
STALE = "عدّل مستخدم آخر هذا المستند بعد أن فتحته؛ أعد تحميله ثم أعد المحاولة"


# ---------- أدوات ----------

def _company(db: Session, cid: uuid.UUID) -> Company:
    c = db.get(Company, cid)
    if c is None or c.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الشركة غير موجودة")
    return c


def _doc(db: Session, did: uuid.UUID, *, include_deleted: bool = False) -> CompanyDocument:
    d = db.get(CompanyDocument, did)
    if d is None or (d.deleted_at is not None and not include_deleted):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المستند غير موجود")
    return d


def out(d: CompanyDocument, today: date, window: int) -> DocumentOut:
    o = DocumentOut.model_validate(d)
    o.status = svc.compute_status(d, today, window)
    o.status_ar = svc.STATUS_LABELS_AR[o.status]
    o.days_left = svc.days_left(d, today)
    return o


def _commit(db: Session) -> None:
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, STALE) from None


def _read_upload(file: UploadFile, limit: int) -> bytes:
    return file.file.read(limit + 1)  # لا نقرأ أكثر من الحد + 1، فالتجاوز يُكشف دون تحميل الملف كاملاً


def _store_version(db: Session, request: Request, user: User, doc_type: DocumentType, file: UploadFile,
                   company: Company, doc: CompanyDocument | None) -> tuple[DocumentVersion, str]:
    """يفحص الملف ثم يخزّنه. عند الرفض: يُسجَّل في التدقيق ويُرفع 422/503 دون تخزين أي شيء."""
    global_mb = int(get_value(db, "uploads.max_size_mb") or 15)
    max_mb = min(global_mb, doc_type.max_size_mb) if doc_type.max_size_mb else global_mb
    max_bytes = max_mb * 1024 * 1024
    data = _read_upload(file, max_bytes)
    ctx = request_ctx(request)

    def reject(code: str, msg: str, http=status.HTTP_422_UNPROCESSABLE_CONTENT, **extra):
        db.rollback()
        audit.record(db, "document.upload_rejected", actor=user, outcome="denied", entity_type="company",
                     entity_id=company.id, details={"code": code, "filename": filecheck.safe_filename(file.filename),
                                                    "size": len(data), "document_type": doc_type.code, **extra},
                     ctx=ctx)
        db.commit()
        raise HTTPException(http, msg)

    try:
        mime, name = filecheck.inspect(data, file.filename, doc_type.allowed_mime, max_bytes)
    except filecheck.FileRejected as e:
        reject(e.code, e.message_ar)
    sha = hashlib.sha256(data).hexdigest()
    try:
        scan, detail = clamav.scan_bytes(data)
    except clamav.ScannerUnavailable as e:
        if not get_settings().allow_unscanned_uploads:
            reject("scanner_unavailable", "تعذّر فحص الملف من الفيروسات حالياً؛ أعد المحاولة لاحقاً",
                   http=status.HTTP_503_SERVICE_UNAVAILABLE, error=str(e)[:200])
        scan, detail = "skipped", "الماسح غير متاح (مسموح بإعداد ALLOW_UNSCANNED_UPLOADS)"
    if scan == "infected":
        reject("infected", "رُفض الملف: اكتُشف فيه برنامج ضار", signature=detail, sha256=sha)

    storage = get_storage()
    key = storage.put(data)
    next_no = (max((v.version_no for v in doc.versions), default=0) + 1) if doc else 1
    v = DocumentVersion(version_no=next_no, storage_key=key, original_filename=name, mime=mime,
                        size_bytes=len(data), sha256=sha, scan_status=scan, scan_detail=detail,
                        uploaded_by=user.id, uploaded_at=utcnow())
    return v, key


def _parse_meta(**fields) -> DocumentMeta:
    try:
        return DocumentMeta(**{k: (v if v not in ("",) else None) for k, v in fields.items()})
    except ValidationError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            [{"loc": err["loc"], "msg": err["msg"]} for err in e.errors()]) from None


# ---------- مستندات الشركة ----------

@router.get("/companies/{company_id}/documents", response_model=CompanyDocuments)
def company_documents(company_id: uuid.UUID, db: Session = Depends(get_db),
                      _: User = Depends(require("documents.view"))):
    company = _company(db, company_id)
    today, window = today_local(), expiring_window_days(db)
    docs = list(db.scalars(select(CompanyDocument).where(CompanyDocument.company_id == company.id,
                                                         CompanyDocument.deleted_at.is_(None))))
    by_type = {d.document_type_id: d for d in docs}
    reqs: dict[uuid.UUID, dict] = {}
    cat_names = {c.id: c.name_ar for c in company.categories}
    rows = db.scalars(select(CategoryDocumentRequirement).where(
        CategoryDocumentRequirement.category_id.in_(list(cat_names))))
    for r in rows:
        e = reqs.setdefault(r.document_type_id, {"document_type": r.document_type, "is_mandatory": False,
                                                 "required_by": []})
        e["is_mandatory"] |= r.is_mandatory
        e["required_by"].append(cat_names[r.category_id])
    req_out = []
    for tid, e in sorted(reqs.items(), key=lambda kv: (kv[1]["document_type"].sort_order,
                                                         kv[1]["document_type"].name_ar)):
        d = by_type.get(tid)
        st = svc.compute_status(d, today, window)
        req_out.append(RequirementStatus(document_type=e["document_type"], is_mandatory=e["is_mandatory"],
                                         required_by=sorted(e["required_by"]), document_id=d.id if d else None,
                                         status=st, status_ar=svc.STATUS_LABELS_AR[st]))
    missing = sum(1 for r in req_out if r.is_mandatory and r.status in ("not_attached", "rejected", "expired"))
    docs.sort(key=lambda d: (d.document_type.sort_order, d.document_type.name_ar))
    return CompanyDocuments(documents=[out(d, today, window) for d in docs], requirements=req_out,
                            missing_mandatory=missing, today=today)


@router.post("/companies/{company_id}/documents", response_model=DocumentOut, status_code=201)
def create_document(company_id: uuid.UUID, request: Request,
                    document_type_id: uuid.UUID = Form(...),
                    doc_no: str | None = Form(None), issuer: str | None = Form(None),
                    issue_date: str | None = Form(None), expiry_date: str | None = Form(None),
                    notes: str | None = Form(None), file: UploadFile | None = File(None),
                    db: Session = Depends(get_db), user: User = Depends(require("documents.upload"))):
    company = _company(db, company_id)
    meta = _parse_meta(doc_no=doc_no, issuer=issuer, issue_date=issue_date, expiry_date=expiry_date, notes=notes)
    dt = db.get(DocumentType, document_type_id)
    if dt is None or not dt.is_active:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نوع المستند غير موجود أو معطّل")
    if db.scalar(select(CompanyDocument.id).where(CompanyDocument.company_id == company.id,
                                                  CompanyDocument.document_type_id == dt.id,
                                                  CompanyDocument.deleted_at.is_(None))):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "للشركة مستند من هذا النوع؛ ارفع إصداراً جديداً منه بدلاً من إنشاء مستند آخر")
    key = None
    try:
        doc = CompanyDocument(company_id=company.id, document_type_id=dt.id, created_by=user.id, updated_by=user.id,
                              verification_status="pending", **meta.model_dump())
        if file is not None and file.filename:
            v, key = _store_version(db, request, user, dt, file, company, None)
            doc.versions.append(v)
        db.add(doc)
        db.flush()
        audit.record(db, "document.create", actor=user, entity_type="company_document", entity_id=doc.id,
                     details={"company_id": str(company.id), "document_type": dt.code, "meta": svc.snapshot(doc),
                              "file": _file_details(doc.current_version)}, ctx=request_ctx(request))
        db.commit()
    except IntegrityError:
        db.rollback()
        _cleanup(key)
        raise HTTPException(status.HTTP_409_CONFLICT, "للشركة مستند من هذا النوع") from None
    except Exception:
        db.rollback()
        _cleanup(key)
        raise
    return out(doc, today_local(), expiring_window_days(db))


def _file_details(v: DocumentVersion | None) -> dict | None:
    if v is None:
        return None
    return {"version_no": v.version_no, "filename": v.original_filename, "mime": v.mime, "size": v.size_bytes,
            "sha256": v.sha256, "scan": v.scan_status}


def _cleanup(key: str | None) -> None:
    if key:
        get_storage().delete_orphan(key)


@router.post("/documents/{document_id}/versions", response_model=DocumentOut, status_code=201)
def upload_version(document_id: uuid.UUID, request: Request, version: int = Form(..., ge=1),
                   file: UploadFile = File(...), db: Session = Depends(get_db),
                   user: User = Depends(require("documents.upload"))):
    """إصدار جديد (تجديد أو استبدال ملف). الإصدارات السابقة تبقى كما هي، والمستند يعود «قيد المراجعة»."""
    doc = _doc(db, document_id)
    company = _company(db, doc.company_id)
    if version != doc.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)
    previous = doc.verification_status
    v, key = _store_version(db, request, user, doc.document_type, file, company, doc)
    try:
        doc.versions.append(v)
        doc.verification_status, doc.verified_by, doc.verified_at, doc.rejection_reason = "pending", None, None, None
        doc.updated_by = user.id
        db.flush()
        audit.record(db, "document.upload", actor=user, entity_type="company_document", entity_id=doc.id,
                     details={"file": _file_details(v), "previous_status": previous}, ctx=request_ctx(request))
        _commit(db)
    except BaseException:
        db.rollback()
        _cleanup(key)
        raise
    return out(doc, today_local(), expiring_window_days(db))


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: uuid.UUID, db: Session = Depends(get_db),
                 user: User = Depends(require("documents.view"))):
    d = _doc(db, document_id, include_deleted="documents.delete" in user.permission_codes)
    return out(d, today_local(), expiring_window_days(db))


@router.patch("/documents/{document_id}", response_model=DocumentOut)
def update_document(document_id: uuid.UUID, body: DocumentUpdate, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require("documents.upload"))):
    doc = _doc(db, document_id)
    _company(db, doc.company_id)
    if body.version != doc.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)
    data = body.model_dump(exclude_unset=True, exclude={"version"})
    before = svc.snapshot(doc)
    for k, v in data.items():
        setattr(doc, k, v)
    if doc.issue_date and doc.expiry_date and doc.issue_date > doc.expiry_date:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "تاريخ الإصدار يجب ألا يكون بعد تاريخ الانتهاء")
    changes = {k: c for k, c in ((k, {"from": before[k], "to": svc.snapshot(doc)[k]}) for k in before)
               if c["from"] != c["to"]}
    if not changes:
        db.rollback()
        return out(_doc(db, document_id), today_local(), expiring_window_days(db))
    reverted = doc.verification_status != "pending"
    # أي تعديل على بيانات مستند تمت مراجعته يعيده للمراجعة
    doc.verification_status, doc.verified_by, doc.verified_at, doc.rejection_reason = "pending", None, None, None
    doc.updated_by = user.id
    audit.record(db, "document.update", actor=user, entity_type="company_document", entity_id=doc.id,
                 details={"changes": changes, "reverted_to_pending": reverted}, ctx=request_ctx(request))
    _commit(db)
    return out(doc, today_local(), expiring_window_days(db))


def _check_reviewable(doc: CompanyDocument, body_version: int, user: User) -> None:
    if body_version != doc.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)
    if doc.current_version is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يوجد ملف مرفوع لهذا المستند")
    if doc.verification_status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, "تمت مراجعة هذا المستند مسبقاً")
    if user.id in {doc.created_by, doc.updated_by, doc.current_version.uploaded_by}:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "لا يجوز مراجعة مستند رفعته أو عدّلته بنفسك")


@router.post("/documents/{document_id}/verify", response_model=DocumentOut)
def verify_document(document_id: uuid.UUID, body: VerifyDocIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require("documents.verify"))):
    doc = _doc(db, document_id)
    _company(db, doc.company_id)
    _check_reviewable(doc, body.version, user)
    doc.verification_status, doc.verified_by, doc.verified_at = "verified", user.id, utcnow()
    audit.record(db, "document.verify", actor=user, entity_type="company_document", entity_id=doc.id,
                 details={"note": body.note, "version_no": doc.current_version.version_no,
                          "sha256": doc.current_version.sha256, "meta": svc.snapshot(doc)}, ctx=request_ctx(request))
    _commit(db)
    return out(doc, today_local(), expiring_window_days(db))


@router.post("/documents/{document_id}/reject", response_model=DocumentOut)
def reject_document(document_id: uuid.UUID, body: RejectDocIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require("documents.verify"))):
    doc = _doc(db, document_id)
    _company(db, doc.company_id)
    _check_reviewable(doc, body.version, user)
    doc.verification_status, doc.rejection_reason = "rejected", body.reason
    doc.verified_by, doc.verified_at = user.id, utcnow()
    audit.record(db, "document.reject", actor=user, entity_type="company_document", entity_id=doc.id,
                 details={"reason": body.reason, "version_no": doc.current_version.version_no},
                 ctx=request_ctx(request))
    _commit(db)
    return out(doc, today_local(), expiring_window_days(db))


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: uuid.UUID, body: DeleteDocIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require("documents.delete"))):
    """حذف منطقي للمستند. الملفات والإصدارات تبقى محفوظة كما هي للتدقيق."""
    doc = _doc(db, document_id)
    if body.version != doc.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)
    doc.deleted_at, doc.deleted_by, doc.delete_reason = utcnow(), user.id, body.reason
    audit.record(db, "document.delete", actor=user, entity_type="company_document", entity_id=doc.id,
                 details={"reason": body.reason, "meta": svc.snapshot(doc)}, ctx=request_ctx(request))
    _commit(db)


@router.get("/documents/{document_id}/versions/{version_id}/download")
def download(document_id: uuid.UUID, version_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require("documents.view"))):
    doc = _doc(db, document_id, include_deleted="documents.delete" in user.permission_codes)
    v = db.get(DocumentVersion, version_id)
    if v is None or v.document_id != doc.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الملف غير موجود")
    ctx = request_ctx(request)
    try:
        data = get_storage().get(v.storage_key)
    except (FileNotFoundError, ValueError):
        data = None
    if data is None or hashlib.sha256(data).hexdigest() != v.sha256:
        audit.record(db, "document.integrity_failure", actor=user, outcome="error", entity_type="document_version",
                     entity_id=v.id, details={"missing": data is None}, ctx=ctx)
        db.commit()
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            "الملف المخزَّن مفقود أو لا يطابق بصمته الأصلية؛ أُبلغ عن ذلك في سجل التدقيق")
    audit.record(db, "document.download", actor=user, entity_type="document_version", entity_id=v.id,
                 details={"document_id": str(doc.id), "version_no": v.version_no}, ctx=ctx)
    db.commit()
    ascii_name = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "._-") else "_" for ch in v.original_filename)
    return Response(content=data, media_type=v.mime, headers={
        # تنزيل دائماً، لا عرض داخل الصفحة، ولا تخمين للنوع، وفي صندوق معزول
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(v.original_filename)}",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "no-store",
    })


# ---------- قائمة عامة للمتابعة ----------

@router.get("/documents", response_model=DocumentPage)
def list_documents(status_: str | None = Query(None, alias="status", pattern="^(" + "|".join(svc.STATUSES) + ")$"),
                   document_type_id: uuid.UUID | None = None, company_id: uuid.UUID | None = None,
                   expiring_within_days: int | None = Query(None, ge=0, le=3650),
                   page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                   db: Session = Depends(get_db), _: User = Depends(require("documents.view"))):
    today, window = today_local(), expiring_window_days(db)
    conds = [CompanyDocument.deleted_at.is_(None),
             CompanyDocument.company_id.in_(select(Company.id).where(Company.deleted_at.is_(None)))]
    if status_:
        conds.append(svc.status_condition(status_, today, window))
    if document_type_id:
        conds.append(CompanyDocument.document_type_id == document_type_id)
    if company_id:
        conds.append(CompanyDocument.company_id == company_id)
    if expiring_within_days is not None:
        conds += [CompanyDocument.expiry_date.is_not(None),
                  CompanyDocument.expiry_date <= today + timedelta(days=expiring_within_days)]
    total = db.scalar(select(func.count(CompanyDocument.id)).where(*conds)) or 0
    items = db.scalars(select(CompanyDocument).where(*conds)
                       .order_by(CompanyDocument.expiry_date.is_(None), CompanyDocument.expiry_date, CompanyDocument.id)
                       .offset((page - 1) * page_size).limit(page_size))
    items = list(items)
    names = {cid: (n, f) for cid, n, f in db.execute(select(Company.id, Company.legal_name, Company.file_no)
                                                    .where(Company.id.in_({d.company_id for d in items})))}
    result = []
    for d in items:
        o = out(d, today, window)
        o.company_name, o.company_file_no = names.get(d.company_id, (None, None))
        result.append(o)
    return DocumentPage(items=result, total=total, page=page, page_size=page_size, today=today)
