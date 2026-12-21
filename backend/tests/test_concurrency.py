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
