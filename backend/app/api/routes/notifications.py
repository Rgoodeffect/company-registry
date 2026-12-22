"""تنبيهات المستخدم الحالي، وتشغيل مهمة التنبيهات يدوياً."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import current_user, request_ctx, require
from app.core.time import utcnow
from app.db.session import get_db
from app.models import AlertRun, Notification, User
from app.services import alerts

router = APIRouter(tags=["التنبيهات"])


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    kind_ar: str = ""
    entity_type: str
    entity_id: uuid.UUID
    company_id: uuid.UUID | None
    threshold_days: int
    due_date: date
    title: str
    body: str
    created_at: datetime
    read_at: datetime | None
    closed_at: datetime | None
    closed_reason: str | None


class NotificationPage(BaseModel):
    items: list[NotificationOut]
    total: int
    unread: int
    page: int
    page_size: int


class AlertRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    run_date: date
    trigger: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    thresholds: str | None
    scanned_documents: int
    scanned_certificates: int
    created_count: int
    closed_count: int
    error: str | None


def _out(n: Notification) -> NotificationOut:
    o = NotificationOut.model_validate(n)
    o.kind_ar = alerts.KIND_LABELS_AR[n.kind]
    return o


def _unread(db: Session, user: User) -> int:
    return db.scalar(select(func.count(Notification.id)).where(
        Notification.user_id == user.id, Notification.read_at.is_(None), Notification.closed_at.is_(None))) or 0


@router.get("/notifications", response_model=NotificationPage)
def my_notifications(unread_only: bool = False, include_closed: bool = False,
                     kind: str | None = Query(None, pattern="^(document_expiry|certificate_expiry)$"),
                     page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                     db: Session = Depends(get_db), user: User = Depends(current_user)):
    conds = [Notification.user_id == user.id]
    if unread_only:
        conds.append(Notification.read_at.is_(None))
    if not include_closed:
        conds.append(Notification.closed_at.is_(None))
    if kind:
        conds.append(Notification.kind == kind)
    total = db.scalar(select(func.count(Notification.id)).where(*conds)) or 0
    # الأقرب انتهاءً أولاً
    items = db.scalars(select(Notification).where(*conds)
                       .order_by(Notification.closed_at.is_not(None), Notification.due_date, Notification.id)
                       .offset((page - 1) * page_size).limit(page_size))
    return NotificationPage(items=[_out(n) for n in items], total=total, unread=_unread(db, user), page=page,
                            page_size=page_size)


@router.get("/notifications/unread-count")
def unread_count(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return {"unread": _unread(db, user)}


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(current_user)):
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:  # تنبيهات الآخرين غير موجودة بالنسبة إليك
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التنبيه غير موجود")
    if n.read_at is None:
        n.read_at = utcnow()
        db.commit()
    return _out(n)


@router.post("/notifications/read-all")
def mark_all_read(db: Session = Depends(get_db), user: User = Depends(current_user)):
    res = db.execute(update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
                     .values(read_at=utcnow()).execution_options(synchronize_session=False))
    db.commit()
    return {"marked": res.rowcount or 0}


@router.post("/alerts/run", response_model=AlertRunOut)
def run_now(request: Request, db: Session = Depends(get_db), user: User = Depends(require("settings.business"))):
    """تشغيل يدوي فوري (مثلاً بعد تعديل العتبات). آمن للتكرار: لا يُنشئ تنبيهاً مكرراً."""
    return alerts.run_alerts(db, trigger="manual", user=user, ctx=request_ctx(request))


@router.get("/alerts/runs", response_model=list[AlertRunOut])
def list_runs(limit: int = Query(30, ge=1, le=200), db: Session = Depends(get_db),
              _: User = Depends(require("reports.view"))):
    return list(db.scalars(select(AlertRun).order_by(AlertRun.started_at.desc()).limit(limit)))
