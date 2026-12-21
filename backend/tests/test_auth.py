from datetime import timedelta

import jwt
from argon2 import PasswordHasher

from app.core.security import ACCESS_COOKIE, CSRF_COOKIE
from app.core.time import utcnow
from app.models import AuditLog, User
from tests.conftest import PASSWORD, login

GENERIC = "اسم المستخدم أو كلمة المرور غير صحيحة، أو الحساب مقفل مؤقتاً"


def test_login_sets_httponly_session_and_csrf_cookie(client, make_user):
    make_user("clerk1", ["registration_clerk"])
    r = login(client, "clerk1")
    set_cookie = " ".join(r.headers.get_list("set-cookie"))
    assert f"{ACCESS_COOKIE}=" in set_cookie and "HttpOnly" in set_cookie.split(f"{CSRF_COOKIE}=")[0]
    assert "SameSite=strict" in set_cookie or "samesite=strict" in set_cookie.lower()
    body = r.json()
    assert body["username"] == "clerk1"
    assert "companies.create" in body["permissions"] and "requests.approve" not in body["permissions"]
    assert "password_hash" not in body
    assert client.get("/api/auth/me").status_code == 200


def test_username_is_case_insensitive(client, make_user):
    make_user("clerk1", ["registration_clerk"])
    login(client, "  CLERK1 ")


def test_password_stored_as_argon2id(db, make_user):
    u = make_user("clerk1", ["registration_clerk"])
    assert u.password_hash.startswith("$argon2id$")
    assert PasswordHasher().verify(u.password_hash, PASSWORD)


def test_wrong_password_and_unknown_user_give_same_generic_error(client, make_user):
    make_user("clerk1", ["registration_clerk"])
    r1 = login(client, "clerk1", "wrong-password", expect=401)
    r2 = login(client, "nobody", "wrong-password", expect=401)
    assert r1.json()["detail"] == r2.json()["detail"] == GENERIC


def test_lockout_after_max_attempts_and_unlock_after_expiry(client, db, make_user):
    u = make_user("clerk1", ["registration_clerk"])
    for _ in range(5):
        login(client, "clerk1", "wrong-password", expect=401)
    db.refresh(u)
    assert u.locked_until is not None and u.locked_until > utcnow()
    login(client, "clerk1", expect=401)  # كلمة المرور الصحيحة مرفوضة أثناء القفل
    actions = [a.action for a in db.query(AuditLog).order_by(AuditLog.id)]
    assert actions.count("auth.lockout") == 1
    reasons = [a.details["reason"] for a in db.query(AuditLog).filter_by(action="auth.login", outcome="failure")]
    assert reasons.count("bad_password") == 5 and reasons[-1] == "locked"
    u.locked_until = utcnow() - timedelta(seconds=1)
    db.commit()
    login(client, "clerk1")
    db.refresh(u)
    assert u.failed_logins == 0 and u.locked_until is None


def test_admin_unlock(as_role, client, db, make_user, users):
    u = make_user("clerk1", ["registration_clerk"])
    for _ in range(5):
        login(client, "clerk1", "wrong-password", expect=401)
    admin = as_role("system_admin")
    assert admin.post(f"/api/users/{u.id}/unlock").status_code == 200
    login(client, "clerk1")


def test_inactive_user_cannot_login(client, make_user):
    make_user("clerk1", ["registration_clerk"], active=False)
    login(client, "clerk1", expect=401)


def test_must_change_password_flow(client, make_user):
    make_user("newbie", ["registration_clerk"], must_change=True)
    r = login(client, "newbie")
    assert r.json()["must_change_password"] is True
    assert client.get("/api/settings").status_code == 403
    assert client.get("/api/auth/me").status_code == 200
    old_cookie = client.cookies.get(ACCESS_COOKIE)

    weak = client.post("/api/auth/change-password", json={"current_password": PASSWORD, "new_password": "short"})
    assert weak.status_code == 422
    same = client.post("/api/auth/change-password", json={"current_password": PASSWORD, "new_password": PASSWORD})
    assert same.status_code == 422
    bad = client.post("/api/auth/change-password",
                      json={"current_password": "nope", "new_password": "An0ther-Str0ng-Pass"})
    assert bad.status_code == 400

    ok = client.post("/api/auth/change-password",
                     json={"current_password": PASSWORD, "new_password": "An0ther-Str0ng-Pass"})
    assert ok.status_code == 200 and ok.json()["must_change_password"] is False
    client.headers["X-CSRF-Token"] = client.cookies.get(CSRF_COOKIE)
    assert client.get("/api/settings").status_code == 200
    # الرمز القديم أُبطل
    client.cookies.set(ACCESS_COOKIE, old_cookie)
    assert client.get("/api/auth/me").status_code == 401


def test_password_policy_rejects_username_in_password(as_role, users):
    admin = as_role("system_admin")
    r = admin.post("/api/users", json={"username": "ahmed", "full_name": "أحمد", "email": "a@x.ly",
                                       "temporary_password": "Ahmed-2026-Secure!", "roles": ["auditor"]})
    assert r.status_code == 422


def test_logout_invalidates_session(client, make_user):
    make_user("clerk1", ["registration_clerk"])
    login(client, "clerk1")
    token = client.cookies.get(ACCESS_COOKIE)
    assert client.post("/api/auth/logout").status_code == 204
    client.cookies.set(ACCESS_COOKIE, token)
    assert client.get("/api/auth/me").status_code == 401


def test_csrf_required_on_mutations(client, make_user):
    make_user("clerk1", ["registration_clerk"])
    login(client, "clerk1")
    good = client.headers.pop("X-CSRF-Token")
    assert client.post("/api/auth/logout").status_code == 403
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": "forged"}).status_code == 403
    # ترويسة صحيحة لكن كوكي CSRF مختلف
    client.cookies.set(CSRF_COOKIE, "different")
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": good}).status_code == 403
    client.cookies.set(CSRF_COOKIE, good)
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": good}).status_code == 204


def test_tampered_and_expired_tokens_rejected(client, db, make_user):
    u = make_user("clerk1", ["registration_clerk"])
    login(client, "clerk1")
    token = client.cookies.get(ACCESS_COOKIE)
    claims = jwt.decode(token, options={"verify_signature": False})
    forged = jwt.encode(claims | {"sub": str(u.id)}, "wrong-key", algorithm="HS256")
    client.cookies.set(ACCESS_COOKIE, forged)
    assert client.get("/api/auth/me").status_code == 401
    none_alg = jwt.encode(claims, None, algorithm="none")
    client.cookies.set(ACCESS_COOKIE, none_alg)
    assert client.get("/api/auth/me").status_code == 401
    from app.core.config import get_settings
    expired = jwt.encode(claims | {"exp": int(utcnow().timestamp()) - 10},
                         get_settings().secret_key.get_secret_value(), algorithm="HS256")
    client.cookies.set(ACCESS_COOKIE, expired)
    assert client.get("/api/auth/me").status_code == 401


def test_deactivated_user_session_ends_immediately(as_role, app, make_user, users):
    from fastapi.testclient import TestClient
    u = make_user("clerk1", ["registration_clerk"])
    with TestClient(app) as c:
        login(c, "clerk1")
        admin = as_role("system_admin")
        assert admin.patch(f"/api/users/{u.id}", json={"is_active": False}).status_code == 200
        assert c.get("/api/auth/me").status_code == 401


def test_security_headers_present(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    for h in ("X-Content-Type-Options", "X-Frame-Options", "Content-Security-Policy", "X-Request-ID"):
        assert h in r.headers
    assert r.headers["Cache-Control"] == "no-store"
