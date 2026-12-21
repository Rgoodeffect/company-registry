from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, request_ctx, require
from app.api.schemas_document import (DocumentTypeCreate, DocumentTypeOut, DocumentTypeUpdate, RequirementIn,
                                      RequirementOut)
from app.db.session import get_db
from app.models import Category, CategoryDocumentRequirement, DocumentType, User
from app.services import audit

router = APIRouter(tags=["أنواع المستندات"])


def _type(db: Session, tid: uuid.UUID) -> DocumentType:
    t = db.get(DocumentType, tid)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "نوع المستند غير موجود")
    return t


@router.get("/document-types", response_model=list[DocumentTypeOut])
def list_types(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return list(db.scalars(select(DocumentType).order_by(DocumentType.sort_order, DocumentType.name_ar)))


@router.post("/document-types", response_model=DocumentTypeOut, status_code=201)
def create_type(body: DocumentTypeCreate, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require("document_types.manage"))):
    if db.scalar(select(DocumentType.id).where((DocumentType.code == body.code) |
                                               (DocumentType.name_ar == body.name_ar))):
        raise HTTPException(status.HTTP_409_CONFLICT, "يوجد نوع مستند بالرمز أو الاسم نفسه")
    t = DocumentType(**body.model_dump(), origin="admin")
    db.add(t)
    db.flush()
    audit.record(db, "document_type.create", actor=user, entity_type="document_type", entity_id=t.id,
                 details=body.model_dump(), ctx=request_ctx(request))
    db.commit()
    return t


@router.patch("/document-types/{type_id}", response_model=DocumentTypeOut)
def update_type(type_id: uuid.UUID, body: DocumentTypeUpdate, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require("document_types.manage"))):
    t = _type(db, type_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("name_ar") and db.scalar(select(DocumentType.id).where(DocumentType.name_ar == data["name_ar"],
                                                                       DocumentType.id != t.id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "يوجد نوع مستند بالاسم نفسه")
    before = {k: getattr(t, k) for k in data}
    for k, v in data.items():
        setattr(t, k, v)
    audit.record(db, "document_type.update", actor=user, entity_type="document_type", entity_id=t.id,
                 details={"before": before, "after": data}, ctx=request_ctx(request))
    db.commit()
    return t


@router.get("/categories/{category_id}/requirements", response_model=list[RequirementOut])
def get_requirements(category_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(current_user)):
    return list(db.scalars(select(CategoryDocumentRequirement)
                           .where(CategoryDocumentRequirement.category_id == category_id)))


@router.put("/categories/{category_id}/requirements", response_model=list[RequirementOut])
def set_requirements(category_id: uuid.UUID, body: list[RequirementIn], request: Request,
                     db: Session = Depends(get_db), user: User = Depends(require("document_types.manage"))):
    """يستبدل قائمة المستندات المطلوبة للتصنيف. تحديدها قرار إداري؛ النظام لا يفترض أي قائمة."""
    cat = db.get(Category, category_id)
    if cat is None or cat.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التصنيف غير موجود")
    ids = [r.document_type_id for r in body]
    if len(ids) != len(set(ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نوع مستند مكرر في القائمة")
    types = {t.id: t for t in db.scalars(select(DocumentType).where(DocumentType.id.in_(ids)))}
    if len(types) != len(ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نوع مستند غير موجود")
    before = [{"type": r.document_type.code, "mandatory": r.is_mandatory} for r in
              db.scalars(select(CategoryDocumentRequirement).where(CategoryDocumentRequirement.category_id == cat.id))]
    db.execute(delete(CategoryDocumentRequirement).where(CategoryDocumentRequirement.category_id == cat.id))
    for r in body:
        db.add(CategoryDocumentRequirement(category_id=cat.id, document_type_id=r.document_type_id,
                                           is_mandatory=r.is_mandatory))
    audit.record(db, "category.requirements_set", actor=user, entity_type="category", entity_id=cat.id,
                 details={"before": before, "after": [{"type": types[r.document_type_id].code,
                                                       "mandatory": r.is_mandatory} for r in body]},
                 ctx=request_ctx(request))
    db.commit()
    return get_requirements(category_id, db, user)
