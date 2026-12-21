from __future__ import annotations

import uuid
from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, CSRF_HEADER, csrf_matches, decode_access_token
from app.db.session import get_db
from app.models import User
from app.services.audit import RequestContext

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def request_ctx(request: Request) -> RequestContext:
    return RequestContext(
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        request_id=getattr(request.state, "request_id", None),
    )


def _unauthorized(detail: str = "يلزم تسجيل الدخول") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=detail)


def _load_user(request: Request, db: Session) -> User:
    token = request.cookies.get(ACCESS_COOKIE)
    claims = decode_access_token(token) if token else None
    if not claims:
        raise _unauthorized()
    try:
        user_id = uuid.UUID(claims["sub"])
    except ValueError:
        raise _unauthorized() from None
    user = db.get(User, user_id)
    if (user is None or not user.is_active or user.deleted_at is not None
            or user.session_version != claims["sv"]):
        raise _unauthorized("انتهت الجلسة")
    # CSRF: double-submit (كوكي + ترويسة) ومربوط بالجلسة الموقعة
    if request.method not in SAFE_METHODS and not csrf_matches(
            claims["csrf"], request.headers.get(CSRF_HEADER), request.cookies.get(CSRF_COOKIE)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="رمز CSRF غير صالح")
    request.state.user = user
    return user


def current_user_allow_password_change(request: Request, db: Session = Depends(get_db)) -> User:
    """للمسارات المسموحة قبل تغيير كلمة المرور الإلزامي (me، تغيير كلمة المرور، الخروج)."""
    return _load_user(request, db)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = _load_user(request, db)
    if user.must_change_password:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="يجب تغيير كلمة المرور أولاً")
    return user


def require(*perms: str) -> Callable[..., User]:
    """يتطلب أن يملك المستخدم كل الصلاحيات المذكورة."""
    def dep(user: User = Depends(current_user)) -> User:
        missing = set(perms) - user.permission_codes
        if missing:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="لا تملك صلاحية تنفيذ هذا الإجراء")
        return user
    return dep
