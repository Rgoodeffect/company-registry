from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, request_ctx, require
from app.api.schemas_company import CategoryCreate, CategoryOut, CategoryUpdate, CategoryWithCount
from app.core.time import utcnow
from app.db.session import get_db
from app.models import Category, Company, User, company_categories
from app.services import audit

router = APIRouter(prefix="/categories", tags=["التصنيفات"])


def _get(db: Session, cid: uuid.UUID) -> Category:
    c = db.get(Category, cid)
    if c is None or c.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التصنيف غير موجود")
    return c


def _name_taken(db: Session, name: str, exclude: uuid.UUID | None = None) -> bool:
    q = select(Category.id).where(Category.name_ar == name, Category.deleted_at.is_(None))
    if exclude:
        q = q.where(Category.id != exclude)
    return db.scalar(q) is not None


@router.get("", response_model=list[CategoryWithCount])
def list_categories(include_inactive: bool = True, db: Session = Depends(get_db), _: User = Depends(current_user)):
    counts = dict(db.execute(
        select(company_categories.c.category_id, func.count())
        .join(Company, Company.id == company_categories.c.company_id)
        .where(Company.deleted_at.is_(None)).group_by(company_categories.c.category_id)).all())
    q = select(Category).where(Category.deleted_at.is_(None)).order_by(Category.sort_order, Category.name_ar)
    if not include_inactive:
        q = q.where(Category.is_active.is_(True))
    return [CategoryWithCount.model_validate(c, from_attributes=True).model_copy(
        update={"companies_count": counts.get(c.id, 0)}) for c in db.scalars(q)]


@router.post("", response_model=CategoryOut, status_code=201)
def create_category(body: CategoryCreate, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require("categories.manage"))):
    if db.scalar(select(Category.id).where(Category.code == body.code)):
        raise HTTPException(status.HTTP_409_CONFLICT, "رمز التصنيف مستخدم")
    if _name_taken(db, body.name_ar.strip()):
        raise HTTPException(status.HTTP_409_CONFLICT, "اسم التصنيف مستخدم")
    c = Category(code=body.code, name_ar=body.name_ar.strip(), description_ar=body.description_ar,
                 sort_order=body.sort_order, origin="admin")
    db.add(c)
    db.flush()
    audit.record(db, "category.create", actor=user, entity_type="category", entity_id=c.id,
                 details={"after": {"code": c.code, "name_ar": c.name_ar}}, ctx=request_ctx(request))
    db.commit()
    return c


@router.patch("/{category_id}", response_model=CategoryOut)
def update_category(category_id: uuid.UUID, body: CategoryUpdate, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require("categories.manage"))):
    c = _get(db, category_id)
    before = {"name_ar": c.name_ar, "description_ar": c.description_ar, "is_active": c.is_active,
              "sort_order": c.sort_order}
    changes = body.model_dump(exclude_unset=True)
    if "name_ar" in changes and changes["name_ar"]:
        changes["name_ar"] = changes["name_ar"].strip()
        if _name_taken(db, changes["name_ar"], exclude=c.id):
            raise HTTPException(status.HTTP_409_CONFLICT, "اسم التصنيف مستخدم")
    for k, v in changes.items():
        if v is not None or k == "description_ar":
            setattr(c, k, v)
    after = {k: getattr(c, k) for k in before}
    audit.record(db, "category.update", actor=user, entity_type="category", entity_id=c.id,
                 details={"before": before, "after": after}, ctx=request_ctx(request))
    db.commit()
    return c


@router.delete("/{category_id}", status_code=204)
def delete_category(category_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require("categories.manage"))):
    c = _get(db, category_id)
    used = db.scalar(select(func.count()).select_from(company_categories)
                     .where(company_categories.c.category_id == c.id))
    if used:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"التصنيف مستخدم في {used} شركة؛ عطّله بدلاً من حذفه")
    c.deleted_at = utcnow()
    c.is_active = False
    audit.record(db, "category.delete", actor=user, entity_type="category", entity_id=c.id,
                 details={"code": c.code, "name_ar": c.name_ar}, ctx=request_ctx(request))
    db.commit()
