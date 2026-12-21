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
