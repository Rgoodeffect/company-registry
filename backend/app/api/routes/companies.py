from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.deps import request_ctx, require
from app.api.schemas_company import (CompanyCreate, CompanyOut, CompanyPage, CompanyUpdate, CompanyWrite, DeleteIn,
                                     DuplicateOut, VersionIn)
from app.core.arabic import normalize_ar, normalize_phone
from app.core.time import utcnow
from app.db.session import get_db
from app.models import Category, Company, CompanyPhone, DuplicateCandidate, User, company_categories
from app.services import audit
from app.services import companies as svc

router = APIRouter(prefix="/companies", tags=["الشركات"])

STALE = "عدّل مستخدم آخر هذه الشركة بعد أن فتحتها؛ أعد تحميلها ثم أعد المحاولة"
UNIQUE_FIELDS = {"file_no": "رقم الملف", "commercial_reg_no": "رقم السجل التجاري", "tax_no": "الرقم الضريبي"}


def _get(db: Session, cid: uuid.UUID, *, include_deleted: bool = False) -> Company:
    c = db.get(Company, cid)
    if c is None or (c.deleted_at is not None and not include_deleted):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الشركة غير موجودة")
    return c


def dup_out(d: DuplicateCandidate) -> DuplicateOut:
    return DuplicateOut.model_validate({**{k: getattr(d, k) for k in DuplicateOut.model_fields
                                          if k not in ("company_a_name", "company_b_name")},
                                        "company_a_name": d.company_a.legal_name,
                                        "company_b_name": d.company_b.legal_name})


def _check_unique(db: Session, c: Company) -> None:
    for field, label in UNIQUE_FIELDS.items():
        val = getattr(c, field)
        if val and db.scalar(select(Company.id).where(getattr(Company, field) == val, Company.id != c.id,
                                                      Company.deleted_at.is_(None))):
            raise HTTPException(status.HTTP_409_CONFLICT, f"{label} «{val}» مسجل لشركة أخرى")


def _apply(db: Session, c: Company, data: dict) -> None:
    cat_ids = data.pop("category_ids", None)
    phones = data.pop("phones", None)
    primary = data.pop("primary_category_id", "unset")
    for k, v in data.items():
        if k in ("needs_human_review",) and v is None:
            continue
        setattr(c, k, v)
    if phones is not None:
        svc.set_phones(c, phones)
    if cat_ids is not None:
        cats = list(db.scalars(select(Category).where(Category.id.in_(set(cat_ids)), Category.deleted_at.is_(None))))
        if len(cats) != len(set(cat_ids)):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "تصنيف غير موجود")
        current = {x.id for x in c.categories}
        if any(not x.is_active and x.id not in current for x in cats):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "لا يمكن إسناد تصنيف معطّل")
        c.categories = cats
    if primary != "unset":
        c.primary_category_id = primary
    cat_set = {x.id for x in c.categories}
    if c.primary_category_id and c.primary_category_id not in cat_set:
        if primary == "unset":
            c.primary_category_id = None  # أُزيل التصنيف الرئيسي من القائمة
        else:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "التصنيف الرئيسي يجب أن يكون من تصنيفات الشركة")
    if c.primary_category_id is None and len(cat_set) == 1:
        c.primary_category_id = next(iter(cat_set))
    c.search_name = svc.build_search_name(c)


def _commit(db: Session) -> None:
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, STALE) from None
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "تعارض مع سجل آخر (رقم ملف أو سجل تجاري أو رقم ضريبي مكرر)") from None


@router.get("", response_model=CompanyPage)
def search_companies(request: Request, q: str | None = Query(None, max_length=200),
                     category_id: uuid.UUID | None = None, record_status: str | None = None,
                     needs_review: bool | None = None, city: str | None = Query(None, max_length=100),
                     has_open_duplicates: bool | None = None, deleted: bool = False,
                     sort: str = Query("name", pattern="^(name|-updated|file_no)$"),
                     page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                     db: Session = Depends(get_db), user: User = Depends(require("companies.view"))):
    if deleted and "companies.delete" not in user.permission_codes:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "لا تملك صلاحية عرض الشركات المحذوفة")
    conds = [Company.deleted_at.is_not(None) if deleted else Company.deleted_at.is_(None)]
    if q and q.strip():
        text_q = normalize_ar(q)
        digits = normalize_phone(q)
        alts = []
        if text_q:
            alts.append(and_(*[Company.search_name.contains(t) for t in text_q.split()]))
        raw = q.strip()
        alts += [Company.file_no == raw, Company.commercial_reg_no == raw, Company.tax_no == raw]
        if len(digits) >= 4:
            alts.append(Company.id.in_(select(CompanyPhone.company_id)
                                       .where(CompanyPhone.number_normalized.contains(digits))))
        conds.append(or_(*alts))
    if category_id:
        conds.append(Company.id.in_(select(company_categories.c.company_id)
                                    .where(company_categories.c.category_id == category_id)))
    if record_status:
        conds.append(Company.record_status == record_status)
    if needs_review is not None:
        conds.append(Company.needs_human_review.is_(needs_review))
    if city:
        conds.append(Company.city == city.strip())
    if has_open_duplicates is not None:
        open_ids = select(DuplicateCandidate.company_a_id).where(DuplicateCandidate.status == "open").union(
            select(DuplicateCandidate.company_b_id).where(DuplicateCandidate.status == "open"))
        conds.append(Company.id.in_(open_ids) if has_open_duplicates else Company.id.not_in(open_ids))
    total = db.scalar(select(func.count(Company.id)).where(*conds)) or 0
    order = {"name": Company.legal_name, "-updated": Company.updated_at.desc(), "file_no": Company.file_no}[sort]
    items = list(db.scalars(select(Company).where(*conds).order_by(order, Company.id)
                            .offset((page - 1) * page_size).limit(page_size)))
    audit.record(db, "company.search", actor=user, entity_type="company",
                 details={"filters": {k: v for k, v in request.query_params.items()}, "total": total},
                 ctx=request_ctx(request))
    db.commit()
    return CompanyPage(items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=CompanyWrite, status_code=201)
def create_company(body: CompanyCreate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require("companies.create"))):
    data = body.model_dump(exclude_unset=True)
    c = Company(created_by=user.id, updated_by=user.id, record_status="pending_review",
                needs_human_review=bool(data.pop("needs_human_review", False)))
    data.setdefault("name_as_source", None)
    _apply(db, c, data)
    _check_unique(db, c)
    db.add(c)
    db.flush()
    dups = svc.record_duplicates(db, c)
    audit.record(db, "company.create", actor=user, entity_type="company", entity_id=c.id,
                 details={"after": svc.snapshot(c), "duplicates": [d.reason for d in dups]}, ctx=request_ctx(request))
    _commit(db)
    return CompanyWrite(company=c, duplicate_warnings=[dup_out(d) for d in dups])


@router.get("/{company_id}", response_model=CompanyOut)
def get_company(company_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require("companies.view"))):
    c = _get(db, company_id, include_deleted="companies.delete" in user.permission_codes)
    audit.record(db, "company.view", actor=user, entity_type="company", entity_id=c.id, ctx=request_ctx(request))
    db.commit()
    return c


@router.patch("/{company_id}", response_model=CompanyWrite)
def update_company(company_id: uuid.UUID, body: CompanyUpdate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require("companies.update"))):
    c = _get(db, company_id)
    if body.version != c.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)
    before = svc.snapshot(c)
    data = body.model_dump(exclude_unset=True, exclude={"version"})
    if "legal_name" in data and not data["legal_name"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الاسم القانوني مطلوب")
    _apply(db, c, data)
    _check_unique(db, c)
    changes = svc.diff(before, svc.snapshot(c))
    if not changes:
        db.rollback()
        return CompanyWrite(company=_get(db, company_id), duplicate_warnings=[])
    reverted = False
    if c.record_status == "verified":
        # أي تعديل على بيانات معتمدة يعيدها للمراجعة
        c.record_status, c.verified_by, c.verified_at = "pending_review", None, None
        reverted = True
    c.updated_by = user.id
    db.flush()
    dups = svc.record_duplicates(db, c)
    audit.record(db, "company.update", actor=user, entity_type="company", entity_id=c.id,
                 details={"changes": changes, "reverted_to_pending_review": reverted,
                          "duplicates": [d.reason for d in dups]}, ctx=request_ctx(request))
    _commit(db)
    return CompanyWrite(company=c, duplicate_warnings=[dup_out(d) for d in dups])


@router.post("/{company_id}/verify", response_model=CompanyOut)
def verify_company(company_id: uuid.UUID, body: VersionIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require("companies.verify"))):
    c = _get(db, company_id)
    if body.version != c.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)
    if c.record_status == "verified":
        raise HTTPException(status.HTTP_409_CONFLICT, "الشركة معتمدة مسبقاً")
    if user.id in (c.created_by, c.updated_by):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "لا يجوز اعتماد بيانات أدخلتها أو عدّلتها بنفسك")
    open_dups = db.scalar(select(func.count(DuplicateCandidate.id)).where(
        DuplicateCandidate.status == "open",
        or_(DuplicateCandidate.company_a_id == c.id, DuplicateCandidate.company_b_id == c.id)))
    if open_dups:
        raise HTTPException(status.HTTP_409_CONFLICT, f"توجد {open_dups} اشتباهات تكرار مفتوحة؛ يجب البت فيها أولاً")
    c.record_status, c.verified_by, c.verified_at = "verified", user.id, utcnow()
    c.needs_human_review = False
    audit.record(db, "company.verify", actor=user, entity_type="company", entity_id=c.id,
                 details={"note": body.note, "review_reasons": c.review_reasons}, ctx=request_ctx(request))
    _commit(db)
    return c


@router.delete("/{company_id}", status_code=204)
def delete_company(company_id: uuid.UUID, body: DeleteIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require("companies.delete"))):
    c = _get(db, company_id)
    if body.version != c.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)
    c.deleted_at, c.deleted_by, c.delete_reason = utcnow(), user.id, body.reason
    audit.record(db, "company.delete", actor=user, entity_type="company", entity_id=c.id,
                 details={"reason": body.reason, "before": svc.snapshot(c)}, ctx=request_ctx(request))
    _commit(db)


@router.post("/{company_id}/restore", response_model=CompanyOut)
def restore_company(company_id: uuid.UUID, body: VersionIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require("companies.delete"))):
    c = _get(db, company_id, include_deleted=True)
    if c.deleted_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "الشركة غير محذوفة")
    if body.version != c.version:
        raise HTTPException(status.HTTP_409_CONFLICT, STALE)
    _check_unique(db, c)
    c.deleted_at = c.deleted_by = c.delete_reason = None
    audit.record(db, "company.restore", actor=user, entity_type="company", entity_id=c.id,
                 details={"note": body.note}, ctx=request_ctx(request))
    _commit(db)
    return c


@router.get("/{company_id}/duplicates", response_model=list[DuplicateOut])
def company_duplicates(company_id: uuid.UUID, db: Session = Depends(get_db),
                       user: User = Depends(require("companies.view"))):
    c = _get(db, company_id, include_deleted=True)
    rows = db.scalars(select(DuplicateCandidate).where(
        or_(DuplicateCandidate.company_a_id == c.id, DuplicateCandidate.company_b_id == c.id))
        .order_by(DuplicateCandidate.created_at))
    return [dup_out(d) for d in rows]
