"""استيراد الجرد: معاينة بلا كتابة، ثم تنفيذ موثق، ثم طابور مراجعة لكل سطر."""
from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import current_user, request_ctx, require
from app.db.session import get_db
from app.models import Company, ImportBatch, ImportRow, User
from app.services import audit
from app.services import importing as svc

router = APIRouter(prefix="/imports", tags=["الاستيراد"])
VIEW_PERMS = {"imports.run", "imports.review", "audit.view"}


def can_view(user: User = Depends(current_user)) -> User:
    if not (VIEW_PERMS & user.permission_codes):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "لا تملك صلاحية تنفيذ هذا الإجراء")
    return user


class OptionsIn(BaseModel):
    category_mapping: dict[str, uuid.UUID] = Field(default_factory=dict, max_length=200)
    mapping_reason: str | None = Field(None, max_length=1000)
    include_unregistered: bool = False
    unregistered_reason: str | None = Field(None, max_length=1000)
    note: str | None = Field(None, max_length=1000)


def _options(raw: str | None) -> svc.Options:
    try:
        o = OptionsIn.model_validate(json.loads(raw) if raw else {})
    except (json.JSONDecodeError, ValidationError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"خيارات الاستيراد غير صالحة: {e}") from None
    return svc.Options(category_mapping={k.strip(): v for k, v in o.category_mapping.items() if k.strip()},
                       mapping_reason=(o.mapping_reason or "").strip() or None,
                       include_unregistered=o.include_unregistered,
                       unregistered_reason=(o.unregistered_reason or "").strip() or None,
                       note=(o.note or "").strip() or None)


def _read(f: UploadFile | None) -> bytes | None:
    if f is None:
        return None
    data = f.file.read(svc.MAX_FILE_BYTES + 1)
    if len(data) > svc.MAX_FILE_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "الملف أكبر من 5 م.ب")
    return data


def _plan(db: Session, staging: bytes, review: bytes | None, opts: svc.Options) -> list[svc.RowPlan]:
    try:
        return svc.plan(db, staging, review, opts)
    except svc.ImportError_ as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None


def _row_preview(p: svc.RowPlan) -> dict:
    rec = p.rec
    c = p.company if p.outcome == "imported" else None
    return {
        "position": p.position, "key": p.key, "outcome": p.outcome, "outcome_ar": svc.OUTCOME_LABELS_AR[p.outcome],
        "message": p.message, "source_page": rec.source_page if rec else None,
        "list_type": rec.list_type if rec else None,
        "sheet_heading": rec.sheet_heading_as_source if rec else None,
        "name_as_source": rec.name_as_source if rec else None,
        "legal_name": c["legal_name"] if c else None, "phones": c["phones"] if c else (rec.phones if rec else []),
        "historical_note": rec.historical_note if rec else None,
        "category_id": str(p.category_id) if p.category_id else None,
        "review_reasons": c["review_reasons"] if c else [],
    }


@router.post("/preview")
def preview(request: Request, staging: UploadFile = File(...), review_sheet: UploadFile | None = File(None),
            options: str | None = Form(None), db: Session = Depends(get_db),
            user: User = Depends(require("imports.run"))):
    """يعرض ما سيحدث لكل سطر دون أن يكتب شيئاً في السجل."""
    opts = _options(options)
    data, review = _read(staging), _read(review_sheet)
    plans = _plan(db, data, review, opts)
    audit.record(db, "import.preview", actor=user, entity_type="import_batch",
                 details={"file": staging.filename, "sha256": svc.sha256(data), "counts": svc.summarize(plans)},
                 ctx=request_ctx(request))
    db.commit()
    return {"file_name": staging.filename, "file_sha256": svc.sha256(data),
            "review_file_name": review_sheet.filename if review_sheet else None,
            "counts": svc.summarize(plans), "headings": svc.headings(db, plans),
            "rows": [_row_preview(p) for p in plans]}


@router.post("", status_code=201)
def run_import(request: Request, staging: UploadFile = File(...), review_sheet: UploadFile | None = File(None),
               options: str | None = Form(None), expected_sha256: str | None = Form(None),
               db: Session = Depends(get_db), user: User = Depends(require("imports.run", "companies.create"))):
    """ينفذ الاستيراد في معاملة واحدة: كل السطور أو لا شيء."""
    opts = _options(options)
    data, review = _read(staging), _read(review_sheet)
    sha = svc.sha256(data)
    if expected_sha256 and expected_sha256 != sha:
        raise HTTPException(status.HTTP_409_CONFLICT, "الملف تغيّر بعد المعاينة؛ عاين الملف من جديد قبل التنفيذ")
    plans = _plan(db, data, review, opts)
    if not any(p.outcome == "imported" for p in plans):
        raise HTTPException(status.HTTP_409_CONFLICT, "لا سطر يُنشئ شركة في هذا الملف بالخيارات الحالية؛ لم يُنفَّذ شيء")
    try:
        batch = svc.commit(db, user, plans, opts, file_name=staging.filename or "staging.json", file_sha=sha,
                           review_name=review_sheet.filename if review_sheet else None,
                           review_sha=svc.sha256(review) if review else None)
        audit.record(db, "import.run", actor=user, entity_type="import_batch", entity_id=batch.id,
                     details={"file": batch.file_name, "sha256": sha, "review_file": batch.review_file_name,
                              "options": batch.options, "counts": batch.counts}, ctx=request_ctx(request))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "استورد مستخدم آخر بعض هذه السطور في اللحظة نفسها؛ عاين الملف من جديد") from None
    return _batch_out(db, batch)


def _batch_out(db: Session, b: ImportBatch) -> dict:
    u = db.get(User, b.created_by)
    return {"id": str(b.id), "source_document": b.source_document, "file_name": b.file_name,
            "file_sha256": b.file_sha256, "review_file_name": b.review_file_name, "options": b.options,
            "counts": b.counts, "note": b.note, "created_at": b.created_at,
            "created_by_username": u.username if u else None, "created_by_name": u.full_name if u else None}


@router.get("")
def list_batches(db: Session = Depends(get_db), user: User = Depends(can_view)):
    return [_batch_out(db, b) for b in db.scalars(select(ImportBatch).order_by(ImportBatch.created_at.desc()))]


@router.get("/{batch_id}")
def get_batch(batch_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(can_view)):
    b = db.get(ImportBatch, batch_id)
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الدفعة غير موجودة")
    return _batch_out(db, b)


@router.get("/{batch_id}/rows")
def batch_rows(batch_id: uuid.UUID, outcome: str | None = None, q: str | None = Query(None, max_length=100),
               queue: bool = Query(False, description="طابور المراجعة: الشركات المستوردة التي لم تُعتمد بعد"),
               page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
               db: Session = Depends(get_db), user: User = Depends(can_view)):
    if db.get(ImportBatch, batch_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الدفعة غير موجودة")
    stmt = select(ImportRow).where(ImportRow.batch_id == batch_id)
    if outcome:
        if outcome not in svc.OUTCOME_LABELS_AR:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نتيجة غير معروفة")
        stmt = stmt.where(ImportRow.outcome == outcome)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(ImportRow.name_as_source.like(like), ImportRow.source_key.like(like)))
    if queue:
        stmt = stmt.join(Company, Company.id == ImportRow.company_id).where(
            ImportRow.outcome == "imported", Company.deleted_at.is_(None), Company.record_status != "verified")
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = list(db.scalars(stmt.order_by(ImportRow.position).offset((page - 1) * page_size).limit(page_size)))
    state = svc.row_company_state(db, [r.company_id for r in rows if r.company_id])
    return {"total": total, "page": page, "page_size": page_size, "items": [{
        "id": str(r.id), "position": r.position, "key": r.source_key, "source_page": r.source_page,
        "list_type": r.list_type, "list_type_ar": svc.LIST_TYPE_LABELS_AR.get(r.list_type or "", r.list_type),
        "sheet_heading": r.sheet_heading, "name_as_source": r.name_as_source, "outcome": r.outcome,
        "outcome_ar": svc.OUTCOME_LABELS_AR[r.outcome], "message": r.message, "review": r.review,
        "company_id": str(r.company_id) if r.company_id else None, "company": state.get(r.company_id),
    } for r in rows]}
