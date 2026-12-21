from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import request_ctx, require
from app.api.schemas import AuditOut
from app.db.session import get_db
from app.models import AuditLog, User
from app.services import audit

router = APIRouter(prefix="/audit-logs", tags=["سجل التدقيق"])


@router.get("", response_model=list[AuditOut])
def list_logs(request: Request, action: str | None = None, entity_type: str | None = None,
              entity_id: str | None = None, actor_id: uuid.UUID | None = None, outcome: str | None = None,
              date_from: datetime | None = None, date_to: datetime | None = None,
              limit: int = Query(100, ge=1, le=500), before_id: int | None = None,
              db: Session = Depends(get_db), actor: User = Depends(require("audit.view"))):
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    for col, val in ((AuditLog.action, action), (AuditLog.entity_type, entity_type),
                     (AuditLog.entity_id, entity_id), (AuditLog.actor_id, actor_id), (AuditLog.outcome, outcome)):
        if val is not None:
            stmt = stmt.where(col == val)
    if date_from:
        stmt = stmt.where(AuditLog.at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.at < date_to)
    if before_id:
        stmt = stmt.where(AuditLog.id < before_id)
    rows = list(db.scalars(stmt))
    audit.record(db, "audit.view", actor=actor, entity_type="audit_log",
                 details={"filters": {k: str(v) for k, v in request.query_params.items()}, "count": len(rows)},
                 ctx=request_ctx(request))
    db.commit()
    return rows


@router.get("/verify")
def verify(request: Request, db: Session = Depends(get_db), actor: User = Depends(require("audit.view"))):
    result = audit.verify_chain(db)
    audit.record(db, "audit.verify", actor=actor, entity_type="audit_log", details=result,
                 outcome="success" if result["ok"] else "failure", ctx=request_ctx(request))
    db.commit()
    return result
