import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.models import AuditLog
from app.services import audit
from tests.conftest import login


def test_actions_are_audited_with_valid_chain(as_role, users, db):
    admin = as_role("system_admin")
    admin.post("/api/users", json={"username": "new1", "full_name": "جديد", "email": "n1@x.ly",
                                   "temporary_password": "Temp-Passw0rd-2026", "roles": ["auditor"]})
    admin.get("/api/users")
    actions = [a.action for a in db.query(AuditLog).order_by(AuditLog.id)]
    assert {"auth.login", "user.create", "user.list"} <= set(actions)
    created = db.query(AuditLog).filter_by(action="user.create").one()
    assert created.actor_username == "system-admin"
    assert "password" not in str(created.details).lower()
    result = admin.get("/api/audit-logs/verify").json()
    assert result["ok"] is True and result["checked"] >= 3


def test_viewing_audit_log_is_itself_audited(as_role, users, db):
    c = as_role("auditor")
    assert c.get("/api/audit-logs", params={"action": "auth.login"}).status_code == 200
    assert db.query(AuditLog).filter_by(action="audit.view").count() == 1


@pytest.mark.parametrize("stmt", ["UPDATE audit_logs SET action='x'", "DELETE FROM audit_logs"])
def test_database_rejects_update_and_delete(db, users, client, stmt):
    login(client, "auditor")
    assert db.query(AuditLog).count() > 0
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text(stmt))
        db.flush()
    db.rollback()


def test_chain_cannot_fork(db, users, client):
    login(client, "auditor")
    first = db.query(AuditLog).order_by(AuditLog.id).first()
    dup = AuditLog(at=first.at, action="forged", outcome="success", prev_hash=first.prev_hash, hash="f" * 64)
    db.add(dup)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_verify_detects_tampering_when_guard_bypassed(db, users, client, as_role):
    login(client, "auditor")
    login(client, "auditor")
    dialect = db.get_bind().dialect.name
    # محاكاة عبث مباشر من مالك قاعدة البيانات بعد تعطيل الحماية
    if dialect == "sqlite":
        db.execute(text("DROP TRIGGER audit_logs_no_update"))
    else:
        db.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_no_update_delete"))
    first_id = db.query(AuditLog.id).order_by(AuditLog.id).first()[0]
    db.execute(text("UPDATE audit_logs SET details = '{\"reason\": \"edited\"}' WHERE id = :i"), {"i": first_id})
    db.commit()
    result = audit.verify_chain(db)
    assert result == {"ok": False, "checked": 1, "broken_at_id": first_id, "reason": "content hash mismatch"}


def test_utc_datetime_normalises_session_timezone():
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    from app.db.base import UTCDateTime
    tripoli = datetime(2026, 12, 21, 13, 0, tzinfo=ZoneInfo("Africa/Tripoli"))
    out = UTCDateTime().process_result_value(tripoli, None)
    assert out.tzinfo == UTC and out.isoformat() == "2026-12-21T11:00:00+00:00"
