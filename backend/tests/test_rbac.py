import pytest

from app.models import Role
from app.rbac.matrix import INCOMPATIBLE, PERMISSIONS, ROLES

ALL_ROLES = list(ROLES)


def test_matrix_references_known_permissions():
    for code, spec in ROLES.items():
        assert set(spec["permissions"]) <= PERMISSIONS.keys(), code


@pytest.mark.parametrize("a,b", INCOMPATIBLE)
def test_separation_of_duties_no_role_combines_incompatible_permissions(a, b):
    for code, spec in ROLES.items():
        assert not {a, b} <= set(spec["permissions"]), f"{code} يجمع {a} و{b}"


def test_system_admin_has_no_business_actions():
    perms = set(ROLES["system_admin"]["permissions"])
    business = {"requests.create", "requests.review", "requests.approve", "certificates.issue",
                "certificates.revoke", "documents.verify", "settings.business"}
    assert not perms & business


def test_auditor_is_read_only():
    perms = ROLES["auditor"]["permissions"]
    assert all(p.endswith(".view") for p in perms)


def test_sync_is_idempotent_and_matches_matrix(db):
    from app.rbac.sync import sync_rbac
    sync_rbac(db)
    sync_rbac(db)
    for role in db.query(Role):
        assert {p.code for p in role.permissions} == set(ROLES[role.code]["permissions"])


# (method, path, json, role -> expected status) ؛ يُحسب المتوقع من المصفوفة
ENDPOINTS = [
    ("GET", "/api/users", None, "users.view"),
    ("GET", "/api/roles", None, "users.view"),
    ("POST", "/api/users", {"username": "x-user", "full_name": "سالم", "email": "x@x.ly",
                            "temporary_password": "Temp-Passw0rd-2026", "roles": ["auditor"]}, "users.manage"),
    ("GET", "/api/audit-logs", None, "audit.view"),
    ("GET", "/api/audit-logs/verify", None, "audit.view"),
    ("PUT", "/api/settings/certificate.validity_months", {"value": 12, "reason": "قرار إداري رقم 1/2026"},
     "settings.business"),
    ("PUT", "/api/settings/uploads.max_size_mb", {"value": 20}, "settings.system"),
]


@pytest.mark.parametrize("role", ALL_ROLES)
@pytest.mark.parametrize("method,path,body,perm", ENDPOINTS, ids=[e[1] + ":" + e[0] for e in ENDPOINTS])
def test_endpoint_permission_matrix(as_role, role, method, path, body, perm):
    c = as_role(role)
    r = c.request(method, path, json=body)
    allowed = perm in ROLES[role]["permissions"]
    if allowed:
        assert r.status_code in (200, 201), (role, path, r.text)
    else:
        assert r.status_code == 403, (role, path, r.status_code)


def test_anonymous_gets_401(client):
    for path in ("/api/users", "/api/audit-logs", "/api/settings", "/api/auth/me"):
        assert client.get(path).status_code == 401


def test_cannot_remove_last_admin_or_change_own_roles(as_role, users, db):
    admin = as_role("system_admin")
    me = users["system_admin"]
    r = admin.patch(f"/api/users/{me.id}", json={"roles": ["auditor"]})
    assert r.status_code == 409
    assert admin.delete(f"/api/users/{me.id}").status_code == 409
    # مدير ثانٍ يحاول تعطيل الأول وهو ليس الأخير → مسموح
    from tests.conftest import login
    second = admin.post("/api/users", json={"username": "admin2", "full_name": "مدير ثان", "email": "a2@x.ly",
                                             "temporary_password": "Temp-Passw0rd-2026", "roles": ["system_admin"]})
    assert second.status_code == 201
    r = admin.patch(f"/api/users/{second.json()['id']}", json={"is_active": False})
    assert r.status_code == 200
    # الآن لا يمكن إزالة المدير الوحيد الفعّال من قِبل أي أحد
    r = admin.patch(f"/api/users/{second.json()['id']}", json={"is_active": True, "roles": ["auditor"]})
    assert r.status_code == 200


def test_role_change_invalidates_existing_session(as_role, users):
    clerk = as_role("registration_clerk")
    admin = as_role("system_admin")
    r = admin.patch(f"/api/users/{users['registration_clerk'].id}", json={"roles": ["auditor"]})
    assert r.status_code == 200 and r.json()["role_codes"] == ["auditor"]
    assert clerk.get("/api/auth/me").status_code == 401


def test_soft_delete_user(as_role, users, db):
    admin = as_role("system_admin")
    target = users["auditor"]
    assert admin.delete(f"/api/users/{target.id}").status_code == 204
    db.refresh(target)
    assert target.deleted_at is not None and not target.is_active
    assert admin.get(f"/api/users/{target.id}").status_code == 404
    assert target.username not in [u["username"] for u in admin.get("/api/users").json()]


def test_duplicate_username_and_email_rejected(as_role, users):
    admin = as_role("system_admin")
    base = {"full_name": "سالم", "temporary_password": "Temp-Passw0rd-2026", "roles": ["auditor"]}
    assert admin.post("/api/users", json=base | {"username": "auditor", "email": "n@x.ly"}).status_code == 409
    assert admin.post("/api/users", json=base | {"username": "new1", "email": "AUDITOR@example.ly"}).status_code == 409
    assert admin.post("/api/users", json=base | {"username": "bad name", "email": "z@x.ly"}).status_code == 422
    assert admin.post("/api/users", json=base | {"username": "new2", "email": "q@x.ly",
                                                  "roles": ["no_such_role"]}).status_code == 422
