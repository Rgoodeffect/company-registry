from datetime import datetime

from fastapi import Response

from app.core.config import get_settings
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE


def set_session_cookies(resp: Response, token: str, csrf: str, expires: datetime) -> None:
    s = get_settings()
    common = {"secure": s.cookie_secure, "samesite": "strict", "domain": s.cookie_domain, "path": "/",
              "expires": expires}
    resp.set_cookie(ACCESS_COOKIE, token, httponly=True, **common)
    # يقرؤه JavaScript ويعيده في ترويسة X-CSRF-Token
    resp.set_cookie(CSRF_COOKIE, csrf, httponly=False, **common)


def clear_session_cookies(resp: Response) -> None:
    s = get_settings()
    for name in (ACCESS_COOKIE, CSRF_COOKIE):
        resp.delete_cookie(name, path="/", domain=s.cookie_domain, secure=s.cookie_secure, samesite="strict")
