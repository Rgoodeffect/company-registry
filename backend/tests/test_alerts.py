"""المرحلة 6: التنبيهات اليومية عند العتبات 90/60/30/15/7، وعدم تكرارها."""
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.time import local_tz, today_local
from app.db import session as db_session
from app.models import AlertRun, AuditLog, Notification, User
from app.services import alerts
from tests.test_certificates import approved_request, configure, issue
from tests.test_documents import PDF, type_id

T = today_local()
DOC_ROLES = ("registration_clerk", "document_reviewer", "department_manager")


@pytest.fixture
def clerk(as_role):
    return as_role("registration_clerk")


@pytest.fixture
def reviewer(as_role):
    return as_role("document_reviewer")


@pytest.fixture
def manager(as_role):
    return as_role("department_manager")


def verified_doc(clerk, reviewer, db, expiry, name="شركة التنبيهات", code="commercial_register", company_id=None):
    if company_id is None:
        company_id = clerk.post("/api/companies", json={"legal_name": name}).json()["company"]["id"]
    r = clerk.post(f"/api/companies/{company_id}/documents",
                   data={"document_type_id": type_id(db, code), "expiry_date": expiry.isoformat(), "doc_no": "77/2026"},
                   files={"file": ("f.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    d = r.json()
    r = reviewer.post(f"/api/documents/{d['id']}/verify", json={"version": d["version"]})
    assert r.status_code == 200, r.text
    return r.json()


def run(day):
    with db_session.new_session() as s:
        r = alerts.run_alerts(s, today=day)
        return r.created_count, r.closed_count


def notes(db, entity_id=None, username=None, open_only=False):
    db.expire_all()
    q = select(Notification).order_by(Notification.created_at, Notification.threshold_days.desc())
    if entity_id:
        q = q.where(Notification.entity_id == uuid.UUID(str(entity_id)))
    if username:
        q = q.where(Notification.user_id == select(User.id).where(User.username == username).scalar_subquery())
    if open_only:
        q = q.where(Notification.closed_at.is_(None))
    return list(db.scalars(q))


@pytest.mark.parametrize("days,level", [(200, None), (91, None), (90, 90), (61, 90), (60, 60), (31, 60), (30, 30),
                                        (16, 30), (15, 15), (8, 15), (7, 7), (1, 7), (0, 7), (-1, 0), (-400, 0)])
def test_alert_level(days, level):
    assert alerts.alert_level(days, [90, 60, 30, 15, 7]) == level


def test_thresholds_once_each_and_never_duplicated(users, clerk, reviewer, db):
    d = verified_doc(clerk, reviewer, db, T + timedelta(days=100))
    assert run(T) == (0, 0)  # أبعد من أكبر عتبة
    created, _ = run(T + timedelta(days=10))  # بقي 90 يوماً
    assert created == len(DOC_ROLES)
    assert run(T + timedelta(days=10)) == (0, 0)  # إعادة التشغيل في اليوم نفسه
    assert run(T + timedelta(days=11)) == (0, 0)  # اليوم التالي، العتبة نفسها
    created, closed = run(T + timedelta(days=45))  # بقي 55 ← عتبة 60، وتُغلق تنبيهات 90
    assert (created, closed) == (3, 3)
    # قفزة (المهمة لم تعمل أياماً): بقي 3 أيام ← تنبيه واحد بعتبة 7 لا ثلاثة (30 و15 و7)
    created, _ = run(T + timedelta(days=97))
    assert created == 3
    created, _ = run(T + timedelta(days=101))  # انتهى أمس
    assert created == 3
    mine = notes(db, d["id"], "registration-clerk")
    assert [n.threshold_days for n in mine] == [90, 60, 7, 0]
    assert [n.closed_reason for n in mine] == ["superseded", "superseded", "superseded", None]
    assert "انتهى" in mine[-1].title and "انتهى أمس" in mine[-1].body and "77/2026" in mine[-1].body
    for _ in range(3):
        assert run(T + timedelta(days=150)) == (0, 0)  # المنتهي لا يتكرر تنبيهه
    total = db.scalar(select(func.count(Notification.id)))
    assert total == 4 * len(DOC_ROLES)
    # كل مستخدم يرى تنبيهاً مفتوحاً واحداً لهذا المستند
    for role in DOC_ROLES:
        assert len(notes(db, d["id"], role.replace("_", "-"), open_only=True)) == 1


def test_document_entered_close_to_expiry_gets_single_alert(users, clerk, reviewer, db):
    d = verified_doc(clerk, reviewer, db, T + timedelta(days=5))
    assert run(T)[0] == 3
    assert {n.threshold_days for n in notes(db, d["id"])} == {7}


def test_only_configured_roles_receive(users, clerk, reviewer, manager, db):
    verified_doc(clerk, reviewer, db, T + timedelta(days=20))
    r = manager.put("/api/settings/alerts.recipient_roles",
                    json={"value": {"document_expiry": ["department_manager"], "certificate_expiry": []}})
    assert r.status_code == 200, r.text
    run(T)
    assert {n.user_id for n in notes(db)} == {users["department_manager"].id}
    for bad in ({"document_expiry": ["no_such_role"], "certificate_expiry": []}, {"document_expiry": []},
                ["department_manager"], {"document_expiry": ["auditor", "auditor"], "certificate_expiry": []}):
        assert manager.put("/api/settings/alerts.recipient_roles", json={"value": bad}).status_code == 422


def test_inactive_users_not_notified(users, clerk, reviewer, db):
    u = db.get(User, users["document_reviewer"].id)
    verified_doc(clerk, reviewer, db, T + timedelta(days=20))
    u.is_active = False
    db.commit()
    run(T)
    assert u.id not in {n.user_id for n in notes(db)}


def test_unverified_rejected_and_deleted_not_alerted(users, clerk, reviewer, manager, db):
    co = clerk.post("/api/companies", json={"legal_name": "مؤسسة المستندات المعلقة"}).json()["company"]
    r = clerk.post(f"/api/companies/{co['id']}/documents",
                   data={"document_type_id": type_id(db, "license"), "expiry_date": (T + timedelta(days=10)).isoformat()},
                   files={"file": ("f.pdf", PDF, "application/pdf")})
    pending = r.json()
    r = clerk.post(f"/api/companies/{co['id']}/documents",
                   data={"document_type_id": type_id(db, "commercial_register"),
                         "expiry_date": (T + timedelta(days=10)).isoformat()},
                   files={"file": ("f.pdf", PDF, "application/pdf")})
    rej = r.json()
    assert reviewer.post(f"/api/documents/{rej['id']}/reject",
                         json={"version": rej["version"], "reason": "غير مقروء"}).status_code == 200
    d = verified_doc(clerk, reviewer, db, T + timedelta(days=10), name="شركة ستُحذف لاحقاً")
    assert run(T)[0] == 3
    assert {n.entity_id for n in notes(db)} == {uuid.UUID(d["id"])}
    # حذف الشركة ← تُغلق تنبيهاتها «لم يعد ينطبق»
    co2 = manager.get(f"/api/companies/{d['company_id']}").json()
    r = manager.request("DELETE", f"/api/companies/{co2['id']}",
                        json={"version": co2["version"], "reason": "سجل مكرر أُدخل بالخطأ"})
    assert r.status_code == 204, r.text
    assert run(T + timedelta(days=1)) == (0, 3)
    assert {n.closed_reason for n in notes(db)} == {"not_applicable"}
    assert pending  # لم يُنبَّه عن المستند قيد المراجعة


def test_renewal_closes_old_cycle_and_starts_new_one(users, clerk, reviewer, db):
    d = verified_doc(clerk, reviewer, db, T + timedelta(days=20))
    run(T)
    # تجديد: تاريخ انتهاء جديد ثم تحقق جديد قبل التشغيل التالي
    r = clerk.patch(f"/api/documents/{d['id']}", json={"version": d["version"],
                                                     "expiry_date": (T + timedelta(days=60)).isoformat()})
    assert r.status_code == 200
    r = reviewer.post(f"/api/documents/{d['id']}/verify", json={"version": r.json()["version"]})
    assert r.status_code == 200
    created, closed = run(T + timedelta(days=1))
    assert (created, closed) == (3, 3)  # الدورة الجديدة تبدأ بعتبة 60
    mine = notes(db, d["id"], "registration-clerk")
    assert [(n.threshold_days, n.closed_reason) for n in mine] == [(30, "renewed"), (60, None)]


def test_renewal_beyond_window_closes_as_renewed(users, clerk, reviewer, db):
    d = verified_doc(clerk, reviewer, db, T + timedelta(days=20))
    run(T)
    r = clerk.patch(f"/api/documents/{d['id']}", json={"version": d["version"],
                                                     "expiry_date": (T + timedelta(days=700)).isoformat()})
    reviewer.post(f"/api/documents/{d['id']}/verify", json={"version": r.json()["version"]})
    assert run(T + timedelta(days=1)) == (0, 3)
    assert {n.closed_reason for n in notes(db)} == {"renewed"}


def test_certificate_expiry_alerts_and_revocation_closes(users, as_role, db):
    clerk, reviewer, approver, manager, issuer = (as_role(r) for r in (
        "registration_clerk", "document_reviewer", "approver", "department_manager", "certificate_issuer"))
    configure(manager)
    cert = issue(issuer, approved_request(db, clerk, reviewer, approver, manager, name="شركة الشهادة المنتهية"))
    expiry = datetime.fromisoformat(cert["expiry_date"]).date()
    # مستند الرخصة في هذا المسار يُستبعد هنا: نفحص تنبيهات الشهادة وحدها
    with db_session.new_session() as s:
        run_ = alerts.run_alerts(s, today=expiry - timedelta(days=25))
        assert run_.scanned_certificates == 1
    cert_notes = [n for n in notes(db) if n.kind == "certificate_expiry"]
    assert {n.user_id for n in cert_notes} == {users["certificate_issuer"].id, users["department_manager"].id}
    assert {n.threshold_days for n in cert_notes} == {30}
    assert cert["serial_no"] in cert_notes[0].title
    r = issuer.post(f"/api/certificates/{cert['id']}/revoke",
                    json={"version": cert["version"], "reason": "إلغاء بقرار إداري موثق"})
    assert r.status_code == 200, r.text
    run(expiry - timedelta(days=24))
    assert {n.closed_reason for n in notes(db) if n.kind == "certificate_expiry"} == {"not_applicable"}


def test_api_shows_only_own_notifications_and_marks_read(users, clerk, reviewer, manager, db, as_role):
    verified_doc(clerk, reviewer, db, T + timedelta(days=10))
    verified_doc(clerk, reviewer, db, T + timedelta(days=50), name="شركة ثانية للتنبيهات")
    run(T)
    r = clerk.get("/api/notifications")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2 and body["unread"] == 2
    assert [n["threshold_days"] for n in body["items"]] == [15, 60]  # الأقرب انتهاءً أولاً
    assert body["items"][0]["kind_ar"] == "انتهاء مستند"
    auditor = as_role("auditor")
    assert auditor.get("/api/notifications").json()["total"] == 0  # المدقق ليس من المستلمين
    nid = body["items"][0]["id"]
    assert auditor.post(f"/api/notifications/{nid}/read").status_code == 404  # تنبيه غيرك غير موجود لك
    assert clerk.post(f"/api/notifications/{nid}/read").json()["read_at"]
    assert clerk.get("/api/notifications/unread-count").json() == {"unread": 1}
    assert clerk.get("/api/notifications", params={"unread_only": True}).json()["total"] == 1
    assert clerk.post("/api/notifications/read-all").json() == {"marked": 1}
    assert clerk.get("/api/notifications/unread-count").json() == {"unread": 0}
    assert reviewer.get("/api/notifications/unread-count").json() == {"unread": 2}  # لكل مستخدم حالته


def test_manual_run_permission_and_audit(users, clerk, reviewer, manager, db):
    verified_doc(clerk, reviewer, db, T + timedelta(days=3))
    assert clerk.post("/api/alerts/run").status_code == 403
    r = manager.post("/api/alerts/run")
    assert r.status_code == 200, r.text
    assert r.json()["created_count"] == 3 and r.json()["trigger"] == "manual"
    assert manager.post("/api/alerts/run").json()["created_count"] == 0
    entries = list(db.scalars(select(AuditLog).where(AuditLog.action == "alerts.run")))
    assert len(entries) == 2 and entries[0].actor_username == "department-manager"
    assert entries[0].details["created"] == 3
    runs = manager.get("/api/alerts/runs").json()
    assert len(runs) == 2 and runs[0]["created_count"] == 0
    assert clerk.get("/api/alerts/runs").status_code == 403


def test_scheduler_runs_once_per_day_after_configured_time(users, clerk, reviewer, db, monkeypatch):
    from app.jobs import alerts as job
    verified_doc(clerk, reviewer, db, T + timedelta(days=3))
    tz = local_tz()
    early = datetime.combine(T, datetime.min.time(), tz).replace(hour=5, minute=59)
    late = early.replace(hour=6, minute=0)
    assert job.due_now(early) is False
    assert job.due_now(late) is True
    assert job.run_once() == 0
    assert job.due_now(late.replace(hour=23)) is False  # تم تشغيل اليوم
    with db_session.new_session() as s:
        r = s.scalars(select(AlertRun)).one()
        assert (r.trigger, r.status, r.created_count) == ("scheduled", "succeeded", 3)
        sys_entry = s.scalars(select(AuditLog).where(AuditLog.action == "alerts.run")).one()
        assert sys_entry.actor_id is None and sys_entry.actor_username == "system"


def test_failed_run_is_recorded_and_retried(users, db, monkeypatch):
    from app.jobs import alerts as job

    def boom(*a, **k):
        raise RuntimeError("قاعدة البيانات غير متاحة")
    monkeypatch.setattr(alerts, "collect_candidates", boom)
    assert job.run_once() == 1
    with db_session.new_session() as s:
        r = s.scalars(select(AlertRun)).one()
        assert r.status == "failed" and "غير متاحة" in r.error
        assert not alerts.scheduled_ran_today(s, today_local())  # تُعاد المحاولة في الدورة التالية
        assert s.scalars(select(AuditLog).where(AuditLog.action == "alerts.run")).one().outcome == "failure"


def test_thresholds_setting_is_respected(users, clerk, reviewer, manager, db):
    assert manager.put("/api/settings/alerts.thresholds_days", json={"value": [45, 10]}).status_code == 200
    d = verified_doc(clerk, reviewer, db, T + timedelta(days=50))
    assert run(T)[0] == 0
    assert run(T + timedelta(days=5))[0] == 3  # بقي 45
    assert {n.threshold_days for n in notes(db, d["id"])} == {45}
