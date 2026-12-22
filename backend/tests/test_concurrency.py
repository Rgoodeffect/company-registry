"""اختبارات التزامن: تُشغَّل فعلياً على PostgreSQL (TEST_DATABASE_URL)."""
import threading

import pytest
from fastapi.testclient import TestClient

from app.db import session as db_session
from app.models import AuditLog, User
from app.services import audit
from tests.conftest import PG_URL

pytestmark = pytest.mark.skipif(not PG_URL, reason="يتطلب PostgreSQL (TEST_DATABASE_URL)")


def _run_parallel(n, fn):
    errors, barrier = [], threading.Barrier(n)

    def worker(i):
        try:
            barrier.wait()
            fn(i)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return errors


def test_concurrent_audit_writes_keep_single_linear_chain(db_url):
    def write(i):
        with db_session.new_session() as db:
            audit.record(db, "test.concurrent", actor_username=f"t{i}", details={"i": i})
            db.commit()
    assert _run_parallel(20, write) == []
    with db_session.new_session() as db:
        assert db.query(AuditLog).filter_by(action="test.concurrent").count() == 20
        assert audit.verify_chain(db)["ok"] is True


def test_concurrent_failed_logins_all_counted(app, make_user, db):
    u = make_user("clerk1", ["registration_clerk"])

    def attempt(_):
        with TestClient(app) as c:
            c.post("/api/auth/login", json={"username": "clerk1", "password": "wrong"})
    assert _run_parallel(4, attempt) == []
    db.expire_all()
    assert db.get(User, u.id).failed_logins == 4
    assert audit.verify_chain(db)["ok"] is True


def test_concurrent_request_numbers_unique_and_gapless(db_url, app, make_user):
    """20 طلباً متوازياً لشركات مختلفة: أرقام فريدة ومتتالية دون فجوات."""
    from app.core.time import today_local
    from app.models import RegistrationRequest
    from tests.conftest import login
    make_user("clerk-c", ["registration_clerk"])
    seed = TestClient(app)
    login(seed, "clerk-c")
    ids = [seed.post("/api/companies", json={"legal_name": f"شركة متوازية {i} {'م' * i}"}).json()["company"]["id"]
           for i in range(20)]
    results = []

    def create(i):
        c = TestClient(app)
        login(c, "clerk-c")
        r = c.post("/api/requests", json={"company_id": ids[i]})
        assert r.status_code == 201, r.text
        results.append(r.json()["request_no"])
    assert _run_parallel(20, create) == []
    year = today_local().year
    assert sorted(results) == [f"REQ-{year}-{n:06d}" for n in range(1, 21)]
    with db_session.new_session() as db:
        assert db.query(RegistrationRequest).count() == 20


def test_concurrent_conflicting_actions_only_one_wins(db_url, app, make_user):
    """مراجعان يتصرفان في الطلب نفسه بالنسخة نفسها في اللحظة نفسها: ينجح واحد فقط."""
    from tests.conftest import login
    make_user("clerk-d", ["registration_clerk"])
    make_user("rev-a", ["document_reviewer"])
    make_user("rev-b", ["document_reviewer"])
    c = TestClient(app)
    login(c, "clerk-d")
    co = c.post("/api/companies", json={"legal_name": "شركة التعارض"}).json()["company"]
    req = c.post("/api/requests", json={"company_id": co["id"]}).json()
    req = c.post(f"/api/requests/{req['id']}/actions/submit", json={"version": req["version"]}).json()
    codes = []

    def act(i):
        cl = TestClient(app)
        login(cl, ["rev-a", "rev-b"][i])
        action = ["mark_deficient", "reject"][i]
        r = cl.post(f"/api/requests/{req['id']}/actions/{action}",
                    json={"version": req["version"], "comment": "قرار متزامن"})
        codes.append(r.status_code)
    assert _run_parallel(2, act) == []
    assert sorted(codes) == [200, 409], codes
    final = c.get(f"/api/requests/{req['id']}").json()
    assert final["status"] in ("deficient", "rejected")
    assert len([e for e in final["events"] if e["action"] in ("mark_deficient", "reject")]) == 1


def test_concurrent_requests_for_same_company_one_wins(db_url, app, make_user):
    from tests.conftest import login
    make_user("clerk-e", ["registration_clerk"])
    c = TestClient(app)
    login(c, "clerk-e")
    co = c.post("/api/companies", json={"legal_name": "شركة الطلب المزدوج"}).json()["company"]
    codes = []

    def create(i):
        cl = TestClient(app)
        login(cl, "clerk-e")
        codes.append(cl.post("/api/requests", json={"company_id": co["id"]}).status_code)
    assert _run_parallel(5, create) == []
    assert sorted(codes) == [201, 409, 409, 409, 409], codes


# ---------- الشهادات ----------

@pytest.fixture
def cert_env(as_role, db):
    from tests.test_certificates import configure
    roles = {r: as_role(r) for r in ("registration_clerk", "document_reviewer", "approver", "department_manager",
                                     "certificate_issuer")}
    configure(roles["department_manager"])
    return roles


def _approved(db, roles, name, requirement=False):
    from tests.test_certificates import approved_request
    return approved_request(db, roles["registration_clerk"], roles["document_reviewer"], roles["approver"],
                            roles["department_manager"], name=name, requirement=requirement)


def test_concurrent_certificate_serials_unique_and_gapless(app, db, cert_env):
    """8 إصدارات متوازية لطلبات مختلفة: أرقام متسلسلة فريدة ومتتالية."""
    from app.core.time import today_local
    from app.models import Certificate
    from tests.conftest import login
    names = ["الفجر", "الصحراء", "المتوسط", "الأطلس", "الجبل الأخضر", "سرت الكبرى", "غدامس", "فزان"]
    reqs = [_approved(db, cert_env, f"مؤسسة {n} للتوريدات", requirement=(i == 0)) for i, n in enumerate(names)]
    serials = []

    def go(i):
        c = TestClient(app)
        login(c, "certificate-issuer")
        r = c.post("/api/certificates", json={"request_id": reqs[i]["id"], "version": reqs[i]["version"]})
        assert r.status_code == 201, r.text
        serials.append(r.json()["serial_no"])
    assert _run_parallel(8, go) == []
    year = today_local().year
    assert sorted(serials) == [f"LJOC-REG-{year}-{n:06d}" for n in range(1, 9)]
    with db_session.new_session() as s:
        assert s.query(Certificate).count() == 8


def test_concurrent_double_issuance_of_same_request_issues_once(app, db, cert_env):
    from app.models import Certificate
    from tests.conftest import login
    req = _approved(db, cert_env, "شركة الإصدار المزدوج", requirement=True)
    codes = []

    def go(_):
        c = TestClient(app)
        login(c, "certificate-issuer")
        codes.append(c.post("/api/certificates", json={"request_id": req["id"], "version": req["version"]}
                            ).status_code)
    assert _run_parallel(4, go) == []
    assert sorted(codes) == [201, 409, 409, 409]
    with db_session.new_session() as s:
        assert s.query(Certificate).count() == 1


def test_concurrent_revoke_and_replace_only_one_wins(app, db, cert_env):
    from app.models import Certificate
    from tests.conftest import login
    from tests.test_certificates import REASON
    issuer = cert_env["certificate_issuer"]
    req = _approved(db, cert_env, "شركة السباق", requirement=True)
    cert = issuer.post("/api/certificates", json={"request_id": req["id"], "version": req["version"]}).json()
    codes = []

    def go(i):
        c = TestClient(app)
        login(c, "certificate-issuer")
        action = "revoke" if i % 2 else "replace"
        codes.append((action, c.post(f"/api/certificates/{cert['id']}/{action}",
                                     json={"version": cert["version"], "reason": REASON}).status_code))
    assert _run_parallel(4, go) == []
    assert len([c for _, c in codes if c in (200, 201)]) == 1, codes
    assert all(c == 409 for _, c in codes if c not in (200, 201)), codes
    with db_session.new_session() as s:
        statuses = sorted(c.status for c in s.query(Certificate))
        assert statuses in (["revoked"], ["issued", "replaced"])


def test_concurrent_alert_runs_never_duplicate(as_role, users, db):
    """6 تشغيلات متوازية للمهمة: تنبيه واحد لكل مستخدم وعتبة."""
    from datetime import timedelta

    from app.core.time import today_local
    from app.models import AlertRun, Notification
    from app.services import alerts
    from tests.test_alerts import verified_doc
    clerk, reviewer = as_role("registration_clerk"), as_role("document_reviewer")
    for i, n in enumerate(["الشروق", "الغروب", "الهلال"]):
        verified_doc(clerk, reviewer, db, today_local() + timedelta(days=5 + i * 20), name=f"شركة {n} للتجارة")

    def go(_):
        with db_session.new_session() as s:
            alerts.run_alerts(s, trigger="manual")
    assert _run_parallel(6, go) == []
    with db_session.new_session() as s:
        assert s.query(Notification).count() == 3 * 3  # 3 مستندات × 3 مستلمين
        runs = s.query(AlertRun).all()
        assert len(runs) == 6 and sum(r.created_count for r in runs) == 9
        assert audit.verify_chain(s)["ok"] is True
