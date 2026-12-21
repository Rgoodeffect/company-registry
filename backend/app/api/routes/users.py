from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import request_ctx, require
from app.api.schemas import ResetPasswordIn, RoleOut, UserCreate, UserOut, UserUpdate
from app.core.security import hash_password, password_policy_errors
from app.core.time import utcnow
from app.db.session import get_db
from app.models import Role, User
from app.services import audit

router = APIRouter(tags=["المستخدمون والأدوار"])
ADMIN_ROLE = "system_admin"


def _get_user(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المستخدم غير موجود")
    return user


def _resolve_roles(db: Session, codes: list[str]) -> list[Role]:
    roles = list(db.scalars(select(Role).where(Role.code.in_(set(codes)))))
    unknown = set(codes) - {r.code for r in roles}
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"أدوار غير معروفة: {sorted(unknown)}")
    return roles


def _active_admins(db: Session, exclude: uuid.UUID | None = None) -> int:
    q = (select(func.count(User.id)).join(User.roles)
         .where(Role.code == ADMIN_ROLE, User.is_active.is_(True), User.deleted_at.is_(None)))
    if exclude:
        q = q.where(User.id != exclude)
    return db.scalar(q) or 0


def _snapshot(u: User) -> dict:
    return {"full_name": u.full_name, "email": u.email, "is_active": u.is_active, "roles": u.role_codes}


@router.get("/roles", response_model=list[RoleOut])
def list_roles(db: Session = Depends(get_db), _: User = Depends(require("users.view"))):
    return list(db.scalars(select(Role).order_by(Role.code)))


@router.get("/users", response_model=list[UserOut])
def list_users(request: Request, q: str | None = Query(None, max_length=100), include_inactive: bool = True,
               db: Session = Depends(get_db), actor: User = Depends(require("users.view"))):
    stmt = select(User).where(User.deleted_at.is_(None)).order_by(User.username)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(func.lower(User.username).like(like) | User.full_name.like(f"%{q}%"))
    if not include_inactive:
        stmt = stmt.where(User.is_active.is_(True))
    users = list(db.scalars(stmt))
    audit.record(db, "user.list", actor=actor, entity_type="user", details={"q": q, "count": len(users)},
                 ctx=request_ctx(request))
    db.commit()
    return users


@router.get("/users/{user_id}", response_model=UserOut)
def get_user(user_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
             actor: User = Depends(require("users.view"))):
    user = _get_user(db, user_id)
    audit.record(db, "user.view", actor=actor, entity_type="user", entity_id=user.id, ctx=request_ctx(request))
    db.commit()
    return user


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, request: Request, db: Session = Depends(get_db),
                actor: User = Depends(require("users.manage"))):
    errors = password_policy_errors(body.temporary_password, body.username)
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, errors)
    if db.scalar(select(User.id).where(func.lower(User.username) == body.username)):
        raise HTTPException(status.HTTP_409_CONFLICT, "اسم المستخدم مستخدم مسبقاً")
    if db.scalar(select(User.id).where(func.lower(User.email) == body.email.lower())):
        raise HTTPException(status.HTTP_409_CONFLICT, "البريد الإلكتروني مستخدم مسبقاً")
    user = User(username=body.username, full_name=body.full_name.strip(), email=body.email.lower(),
                password_hash=hash_password(body.temporary_password), must_change_password=True,
                roles=_resolve_roles(db, body.roles), created_by=actor.id)
    db.add(user)
    db.flush()
    audit.record(db, "user.create", actor=actor, entity_type="user", entity_id=user.id,
                 details={"after": _snapshot(user) | {"username": user.username}}, ctx=request_ctx(request))
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserUpdate, request: Request, db: Session = Depends(get_db),
                actor: User = Depends(require("users.manage"))):
    user = _get_user(db, user_id)
    before = _snapshot(user)
    if body.email is not None and body.email.lower() != user.email:
        if db.scalar(select(User.id).where(func.lower(User.email) == body.email.lower(), User.id != user.id)):
            raise HTTPException(status.HTTP_409_CONFLICT, "البريد الإلكتروني مستخدم مسبقاً")
        user.email = body.email.lower()
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
    removes_admin = (body.roles is not None and ADMIN_ROLE in before["roles"] and ADMIN_ROLE not in body.roles) \
        or (body.is_active is False and ADMIN_ROLE in before["roles"])
    if removes_admin and _active_admins(db, exclude=user.id) == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن إزالة آخر مدير نظام فعّال")
    if user.id == actor.id and (body.is_active is False or (body.roles is not None and set(body.roles) != set(before["roles"]))):
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكنك تعطيل حسابك أو تغيير أدوارك بنفسك")
    if body.roles is not None:
        user.roles = _resolve_roles(db, body.roles)
    if body.is_active is not None and body.is_active != user.is_active:
        user.is_active = body.is_active
        if not body.is_active:
            user.session_version += 1
    if body.roles is not None and set(body.roles) != set(before["roles"]):
        user.session_version += 1  # تطبيق الأدوار الجديدة بجلسة جديدة
    audit.record(db, "user.update", actor=actor, entity_type="user", entity_id=user.id,
                 details={"before": before, "after": _snapshot(user)}, ctx=request_ctx(request))
    db.commit()
    return user


@router.post("/users/{user_id}/reset-password", response_model=UserOut)
def reset_password(user_id: uuid.UUID, body: ResetPasswordIn, request: Request, db: Session = Depends(get_db),
                   actor: User = Depends(require("users.manage"))):
    user = _get_user(db, user_id)
    errors = password_policy_errors(body.temporary_password, user.username)
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, errors)
    user.password_hash = hash_password(body.temporary_password)
    user.must_change_password = True
    user.failed_logins, user.locked_until = 0, None
    user.session_version += 1
    audit.record(db, "user.reset_password", actor=actor, entity_type="user", entity_id=user.id,
                 ctx=request_ctx(request))
    db.commit()
    return user


@router.post("/users/{user_id}/unlock", response_model=UserOut)
def unlock_user(user_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                actor: User = Depends(require("users.manage"))):
    user = _get_user(db, user_id)
    user.failed_logins, user.locked_until = 0, None
    audit.record(db, "user.unlock", actor=actor, entity_type="user", entity_id=user.id, ctx=request_ctx(request))
    db.commit()
    return user


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                actor: User = Depends(require("users.manage"))):
    user = _get_user(db, user_id)
    if user.id == actor.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكنك حذف حسابك")
    if ADMIN_ROLE in user.role_codes and _active_admins(db, exclude=user.id) == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن حذف آخر مدير نظام فعّال")
    user.deleted_at = utcnow()
    user.is_active = False
    user.session_version += 1
    audit.record(db, "user.delete", actor=actor, entity_type="user", entity_id=user.id,
                 details={"before": _snapshot(user)}, ctx=request_ctx(request))
    db.commit()
