from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import request_ctx, require
from app.api.routes.companies import dup_out
from app.api.schemas_company import DuplicateOut, ResolveIn
from app.core.time import utcnow
from app.db.session import get_db
from app.models import DuplicateCandidate, User
from app.services import audit

router = APIRouter(prefix="/duplicates", tags=["اشتباهات التكرار"])


@router.get("", response_model=list[DuplicateOut])
def list_duplicates(status_: str = Query("open", alias="status", pattern="^(open|not_duplicate|confirmed_duplicate|all)$"),
                    limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db),
                    _: User = Depends(require("companies.view"))):
    q = select(DuplicateCandidate).order_by(DuplicateCandidate.created_at).limit(limit)
    if status_ != "all":
        q = q.where(DuplicateCandidate.status == status_)
    return [dup_out(d) for d in db.scalars(q)]


@router.post("/{dup_id}/resolve", response_model=DuplicateOut)
def resolve(dup_id: uuid.UUID, body: ResolveIn, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require("companies.verify"))):
    d = db.get(DuplicateCandidate, dup_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الاشتباه غير موجود")
    if d.status != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, "تم البت في هذا الاشتباه مسبقاً")
    # القرار تسجيل فقط؛ لا دمج آلي. «تكرار مؤكد» يعني أن على الإدارة معالجة السجلين يدوياً
    d.status, d.resolution_note, d.resolved_by, d.resolved_at = body.status, body.note, user.id, utcnow()
    audit.record(db, "duplicate.resolve", actor=user, entity_type="duplicate_candidate", entity_id=d.id,
                 details={"status": body.status, "note": body.note, "companies": [str(d.company_a_id),
                                                                                str(d.company_b_id)],
                          "reason": d.reason}, ctx=request_ctx(request))
    db.commit()
    return dup_out(d)
