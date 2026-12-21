from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.cookies import clear_session_cookies, set_session_cookies
from app.api.deps import current_user_allow_password_change, request_ctx
from app.api.schemas import ChangePasswordIn, LoginIn, MeOut, UserOut
from app.core.config import get_settings
from app.core.security import (create_access_token, hash_password, needs_rehash, password_policy_errors,
                               verify_password)
from app.core.time import utcnow
from app.db.session import get_db
from app.models import User
from app.services import audit

router = APIRouter(prefix="/auth", tags=["المصادقة"])
INVALID_LOGIN = "اسم المستخدم أو كلمة المرور غير صحيحة، أو الحساب مقفل مؤقتاً"


def me_out(user: User) -> MeOut:
    base = UserOut.model_validate(user, from_attributes=True).model_dump()
    return MeOut(**base, permissions=sorted(user.permission_codes))


@router.post("/login", response_model=MeOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    ctx = request_ctx(request)
    username = body.username.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.username) == username, User.deleted_at.is_(None)))
    password_ok = verify_password(body.password, user.password_hash if user else None)
    now = utcnow()

    if user is None:
        audit.record(db, "auth.login", outcome="failure", actor_username=username[:64],
                     details={"reason": "unknown_user"}, ctx=ctx)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_LOGIN)

    reason = None
    if not user.is_active:
        reason = "inactive"
    elif user.locked_until and user.locked_until > now:
        reason = "locked"
    elif not password_ok:
        reason = "bad_password"
        # زيادة ذرية في قاعدة البيانات حتى لا تضيع محاولات متزامنة
        failures = db.execute(update(User).where(User.id == user.id)
                              .values(failed_logins=User.failed_logins + 1)
                              .returning(User.failed_logins)).scalar_one()
        if failures >= s.login_max_attempts:
            db.execute(update(User).where(User.id == user.id)
                       .values(failed_logins=0, locked_until=now + timedelta(minutes=s.lockout_minutes)))
            db.refresh(user)
            audit.record(db, "auth.lockout", actor=user, entity_type="user", entity_id=user.id,
                         details={"until": user.locked_until.isoformat()}, ctx=ctx)
    if reason:
        audit.record(db, "auth.login", outcome="failure", actor=user, entity_type="user", entity_id=user.id,
                     details={"reason": reason}, ctx=ctx)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_LOGIN)

    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    audit.record(db, "auth.login", actor=user, entity_type="user", entity_id=user.id, ctx=ctx)
    db.commit()
    token, csrf, exp = create_access_token(user.id, user.session_version)
    set_session_cookies(response, token, csrf, exp)
    return me_out(user)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, user: User = Depends(current_user_allow_password_change),
           db: Session = Depends(get_db)):
    user.session_version += 1  # يبطل الرمز الحالي فوراً
    audit.record(db, "auth.logout", actor=user, entity_type="user", entity_id=user.id, ctx=request_ctx(request))
    db.commit()
    clear_session_cookies(response)
    response.status_code = 204
    return response


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user_allow_password_change)):
    return me_out(user)


@router.post("/change-password", response_model=MeOut)
def change_password(body: ChangePasswordIn, request: Request, response: Response,
                    user: User = Depends(current_user_allow_password_change), db: Session = Depends(get_db)):
    ctx = request_ctx(request)
    if not verify_password(body.current_password, user.password_hash):
        audit.record(db, "auth.change_password", outcome="failure", actor=user, entity_type="user",
                     entity_id=user.id, details={"reason": "bad_current_password"}, ctx=ctx)
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "كلمة المرور الحالية غير صحيحة")
    errors = password_policy_errors(body.new_password, user.username)
    if verify_password(body.new_password, user.password_hash):
        errors.append("يجب أن تختلف كلمة المرور الجديدة عن الحالية")
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, errors)
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    user.password_changed_at = utcnow()
    user.session_version += 1
    audit.record(db, "auth.change_password", actor=user, entity_type="user", entity_id=user.id, ctx=ctx)
    db.commit()
    token, csrf, exp = create_access_token(user.id, user.session_version)
    set_session_cookies(response, token, csrf, exp)
    return me_out(user)
