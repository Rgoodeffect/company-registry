import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.time import today_local
from app.models import AuditLog, Category, CompanyDocument, DocumentType, RegistrationRequest, SystemSetting
from app.models.request import REQUEST_STATUSES
from app.rbac.matrix import ROLES
from app.services import workflow as wf
from tests.conftest import login

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"


@pytest.fixture
def clerk(as_role):
    return as_role("registration_clerk")


@pytest.fixture
def reviewer(as_role):
    return as_role("document_reviewer")


@pytest.fixture
def approver(as_role):
    return as_role("approver")


@pytest.fixture
def manager(as_role):
    return as_role("department_manager")


def _id(db, model, code):
    return str(db.scalar(select(model.id).where(model.code == code)))


def make_ready_company(db, clerk, reviewer, manager, name="شركة جاهزة للتسجيل", requirement=True):
    """شركة معتمدة البيانات، في تصنيف له متطلب إلزامي (الرخصة)، ومستندها معتمد وساري."""
    oil, lic = _id(db, Category, "oil_services"), _id(db, DocumentType, "license")
    if requirement:
        assert manager.put(f"/api/categories/{oil}/requirements",
                           json=[{"document_type_id": lic, "is_mandatory": True}]).status_code == 200
    co = clerk.post("/api/companies", json={"legal_name": name, "category_ids": [oil]}).json()["company"]
    r = clerk.post(f"/api/companies/{co['id']}/documents",
                   data={"document_type_id": lic, "expiry_date": (today_local() + timedelta(days=365)).isoformat()},
                   files={"file": ("l.pdf", PDF, "application/pdf")})
    d = r.json()
    assert reviewer.post(f"/api/documents/{d['id']}/verify", json={"version": d["version"]}).status_code == 200
    co = reviewer.post(f"/api/companies/{co['id']}/verify", json={"version": co["version"]}).json()
    return co, d


def act(c, req, action, expect=200, comment="تعليل الإجراء"):
    r = c.post(f"/api/requests/{req['id']}/actions/{action}", json={"version": req["version"], "comment": comment})
    assert r.status_code == expect, r.text
    return r.json()


def new_request(c, company_id, expect=201):
    r = c.post("/api/requests", json={"company_id": company_id})
    assert r.status_code == expect, r.text
    return r.json()


def satisfy_all(c, req):
    for item in req["checklist"]:
        r = c.patch(f"/api/requests/{req['id']}/checklist/{item['id']}", json={"version": req["version"],
                                                                                "is_satisfied": True})
        assert r.status_code == 200, r.text
        req = r.json()
    return req


# ---------- المسار الكامل ----------

def test_full_happy_path_with_timeline(clerk, reviewer, approver, manager, db):
    co, doc = make_ready_company(db, clerk, reviewer, manager)
    req = new_request(clerk, co["id"])
    assert req["status"] == "new" and req["status_ar"] == "جديد"
    assert req["request_no"] == f"REQ-{today_local().year}-000001"
    assert [(i["label"], i["is_mandatory"], i["document_status"]) for i in req["checklist"]] == [
        ("الرخصة", True, "valid")]
    assert req["allowed_actions"] == ["submit"]
    req = act(clerk, req, "submit")
    assert req["status"] == "under_review" and req["submitted_at"]
    assert act(reviewer, req, "mark_complete", expect=409)["detail"]["problems"] == ["بند غير مستوفٍ: الرخصة"]
    req = satisfy_all(reviewer, req)
    assert req["readiness_problems"] == []
    req = act(reviewer, req, "mark_complete")
    assert req["status"] == "complete"
    req = act(approver, req, "approve", comment="معتمد")
    assert req["status"] == "approved" and req["decided_at"] and req["decision_note"] == "معتمد"
    assert [(e["action"], e["to_status"]) for e in req["events"]] == [
        ("create", "new"), ("submit", "under_review"), ("checklist", "under_review"),
        ("mark_complete", "complete"), ("approve", "approved")]
    actions = set(db.scalars(select(AuditLog.action)))
    assert {"request.create", "request.submit", "request.mark_complete", "request.approve",
            "request.checklist_update"} <= actions


def test_deficient_loop_requires_comment(clerk, reviewer, manager, db):
    co, _ = make_ready_company(db, clerk, reviewer, manager)
    req = act(clerk, new_request(clerk, co["id"]), "submit")
    act(reviewer, req, "mark_deficient", expect=422, comment="")
    req = act(reviewer, req, "mark_deficient", comment="ينقص تفويض المفوّض")
    assert req["status"] == "deficient"
    assert act(reviewer, req, "mark_complete", expect=409)
    upd = clerk.patch(f"/api/requests/{req['id']}", json={"version": req["version"], "notes": "أُرفق التفويض"})
    assert upd.status_code == 200
    req = act(clerk, upd.json(), "submit")
    assert req["status"] == "under_review"


# ---------- كل انتقال مسموح أو ممنوع ----------

@pytest.fixture
def superuser(make_user, app, db):
    """مستخدم يملك كل صلاحيات الطلبات، مع تعطيل فصل المهام، لاختبار آلة الحالات وحدها."""
    db.get(SystemSetting, "workflow.enforce_separation_of_duties").value = False
    db.commit()
    make_user("allperm", ["registration_clerk", "document_reviewer", "approver", "department_manager"])
    c = TestClient(app)
    login(c, "allperm")
    return c


@pytest.mark.parametrize("status", REQUEST_STATUSES)
def test_state_machine_every_action_from_every_status(superuser, clerk, reviewer, manager, db, status):
    co, _ = make_ready_company(db, clerk, reviewer, manager, name=f"شركة الحالة {status}")
    req = new_request(superuser, co["id"])
    r = db.get(RegistrationRequest, uuid.UUID(req["id"]))
    r.status = status
    r.suspended_from = "under_review" if status == "suspended" else None
    db.commit()
    for action in wf.ACTIONS:
        cur = superuser.get(f"/api/requests/{req['id']}").json()
        if action == "issue_certificate":  # له مسار خاص (POST /api/certificates)؛ يُختبر في test_certificates
            assert superuser.post(f"/api/requests/{req['id']}/actions/{action}",
                                  json={"version": cur["version"]}).status_code == 400
            continue
        allowed = wf.find_transition(action, status) is not None
        res = superuser.post(f"/api/requests/{req['id']}/actions/{action}",
                             json={"version": cur["version"], "comment": "اختبار الانتقال"})
        if allowed:
            # مسموح بنيوياً: إما نجح، أو رُفض لشرط مسبق (قائمة مشاكل) لا لأن الانتقال ممنوع
            assert res.status_code == 200 or isinstance(res.json()["detail"], dict), (status, action, res.text)
            if res.status_code == 200:
                expected = wf.find_transition(action, status).to_status or "under_review"
                assert res.json()["status"] == expected
                r = db.get(RegistrationRequest, uuid.UUID(req["id"]))
                db.refresh(r)
                r.status, r.suspended_from = status, ("under_review" if status == "suspended" else None)
                db.commit()
        else:
            assert res.status_code == 409 and res.json()["detail"].startswith("لا يمكن"), (status, action)
    assert superuser.post(f"/api/requests/{req['id']}/actions/delete_everything",
                          json={"version": 1}).status_code == 404


def test_terminal_states_have_no_actions():
    for s in ("rejected", "certificate_issued"):
        assert not [t for t in wf.TRANSITIONS if t.from_status == s]


# ---------- فصل المهام ----------

def test_separation_of_duties_per_request(make_user, app, clerk, reviewer, manager, approver, db):
    co, _ = make_ready_company(db, clerk, reviewer, manager)
    # مستخدم يجمع الإدخال والمراجعة (دوران) — يُمنع من مراجعة طلب أدخله
    make_user("cr", ["registration_clerk", "document_reviewer"])
    make_user("ra", ["document_reviewer", "approver"])
    cr, ra = TestClient(app), TestClient(app)
    login(cr, "cr")
    login(ra, "ra")
    req = act(cr, new_request(cr, co["id"]), "submit")
    assert "mark_complete" not in req["allowed_actions"]
    res = act(cr, req, "mark_deficient", expect=403)
    assert "فصل المهام" in res["detail"]
    # مراجع ثم معتمد بالشخص نفسه ← ممنوع
    req = satisfy_all(ra, req)
    req = act(ra, req, "mark_complete")
    assert "فصل المهام" in act(ra, req, "approve", expect=403)["detail"]
    # تعطيل الشرط يحتاج سبباً موثقاً
    assert manager.put("/api/settings/workflow.enforce_separation_of_duties", json={"value": False}).status_code == 422
    r = manager.put("/api/settings/workflow.enforce_separation_of_duties",
                    json={"value": False, "reason": "قرار الإدارة رقم 12 لسنة 2026"})
    assert r.status_code == 200
    log = db.scalars(select(AuditLog).where(AuditLog.action == "setting.update")).all()[-1]
    assert log.details["reason"] == "قرار الإدارة رقم 12 لسنة 2026"
    req = ra.get(f"/api/requests/{req['id']}").json()
    assert act(ra, req, "approve")["status"] == "approved"


# ---------- الشروط المسبقة ----------

def test_readiness_blocks_unverified_company_and_expired_document(clerk, reviewer, approver, manager, db):
    co, doc = make_ready_company(db, clerk, reviewer, manager)
    req = satisfy_all(reviewer, act(clerk, new_request(clerk, co["id"]), "submit"))
    # تعديل بيانات الشركة يعيدها للمراجعة ← لا استيفاء
    c = clerk.get(f"/api/companies/{co['id']}").json()
    clerk.patch(f"/api/companies/{co['id']}", json={"version": c["version"], "city": "طرابلس"})
    res = act(reviewer, reviewer.get(f"/api/requests/{req['id']}").json(), "mark_complete", expect=409)
    assert "بيانات الشركة لم تُعتمد بعد من مراجع البيانات" in res["detail"]["problems"]
    c = clerk.get(f"/api/companies/{co['id']}").json()
    reviewer.post(f"/api/companies/{co['id']}/verify", json={"version": c["version"]})
    req = act(reviewer, reviewer.get(f"/api/requests/{req['id']}").json(), "mark_complete")
    # المستند انتهى بين الاستيفاء والاعتماد ← يُمنع الاعتماد
    d = db.get(CompanyDocument, uuid.UUID(doc["id"]))
    d.expiry_date = today_local() - timedelta(days=1)
    db.commit()
    res = act(approver, req, "approve", expect=409)
    assert res["detail"]["problems"] == ["المستند «الرخصة» حالته الآن «منتهٍ»"]


def test_empty_checklist_blocks_completion(clerk, reviewer, manager, db):
    co, _ = make_ready_company(db, clerk, reviewer, manager, requirement=False)
    req = act(clerk, new_request(clerk, co["id"]), "submit")
    assert req["checklist"] == []
    res = act(reviewer, req, "mark_complete", expect=409)
    assert any("قائمة التحقق فارغة" in p for p in res["detail"]["problems"])
    # المراجع يضيف بنداً
    r = reviewer.post(f"/api/requests/{req['id']}/checklist", json={"version": req["version"],
                                                                     "label": "مطابقة الختم الرسمي"})
    assert r.status_code == 201
    req = satisfy_all(reviewer, r.json())
    assert act(reviewer, req, "mark_complete")["status"] == "complete"


def test_checklist_rules(clerk, reviewer, manager, db):
    oil, lic = _id(db, Category, "oil_services"), _id(db, DocumentType, "license")
    manager.put(f"/api/categories/{oil}/requirements", json=[{"document_type_id": lic, "is_mandatory": True}])
    co = clerk.post("/api/companies", json={"legal_name": "شركة بلا مستند", "category_ids": [oil]}).json()["company"]
    req = new_request(clerk, co["id"])
    item = req["checklist"][0]
    assert item["document_status"] == "not_attached"
    # لا تحديث قبل الإحالة
    assert reviewer.patch(f"/api/requests/{req['id']}/checklist/{item['id']}",
                          json={"version": req["version"], "is_satisfied": True}).status_code == 409
    req = act(clerk, req, "submit")
    # المستند غير مرفق ← لا يُعتبر البند مستوفياً
    r = reviewer.patch(f"/api/requests/{req['id']}/checklist/{item['id']}",
                       json={"version": req["version"], "is_satisfied": True})
    assert r.status_code == 409 and "غير مرفق" in r.json()["detail"]
    assert clerk.post(f"/api/requests/{req['id']}/checklist", json={"version": req["version"],
                                                                     "label": "بند"}).status_code == 403
    r = reviewer.post(f"/api/requests/{req['id']}/checklist", json={"version": req["version"], "label": "بند إضافي"})
    req = r.json()
    custom = req["checklist"][-1]
    req = reviewer.patch(f"/api/requests/{req['id']}/checklist/{custom['id']}",
                         json={"version": req["version"], "is_satisfied": True}).json()
    r = reviewer.patch(f"/api/requests/{req['id']}/checklist/{custom['id']}",
                       json={"version": req["version"], "is_satisfied": False})
    assert r.status_code == 422  # إلغاء الاستيفاء يحتاج ملاحظة


def test_checklist_picks_up_requirements_added_later(clerk, reviewer, manager, db):
    co, _ = make_ready_company(db, clerk, reviewer, manager, requirement=False)
    req = new_request(clerk, co["id"])
    assert req["checklist"] == []
    oil, cr = _id(db, Category, "oil_services"), _id(db, DocumentType, "commercial_register")
    manager.put(f"/api/categories/{oil}/requirements", json=[{"document_type_id": cr, "is_mandatory": True}])
    req = act(clerk, req, "submit")
    assert [i["label"] for i in req["checklist"]] == ["السجل التجاري"]
    ev = [e for e in req["events"] if e["action"] == "submit"][0]
    assert ev["details"]["checklist_added"] == ["السجل التجاري"]


# ---------- الإسناد ----------

def test_assignment(make_user, app, clerk, reviewer, manager, db):
    co, _ = make_ready_company(db, clerk, reviewer, manager)
    req = new_request(clerk, co["id"])
    assert manager.post(f"/api/requests/{req['id']}/assign", json={"version": req["version"],
                                                                    "user_id": None}).status_code == 200
    req = act(clerk, clerk.get(f"/api/requests/{req['id']}").json(), "submit")
    rev2 = make_user("reviewer2", ["document_reviewer"])
    clerk_user = db.scalar(select(RegistrationRequest.created_by))
    assert clerk.post(f"/api/requests/{req['id']}/assign", json={"version": req["version"],
                                                                  "user_id": str(rev2.id)}).status_code == 403
    r = manager.post(f"/api/requests/{req['id']}/assign", json={"version": req["version"], "user_id": str(clerk_user)})
    assert r.status_code == 422  # لا يملك صلاحية المراجعة
    r = manager.post(f"/api/requests/{req['id']}/assign", json={"version": req["version"], "user_id": str(rev2.id)})
    assert r.status_code == 200 and r.json()["assigned_to"] == str(rev2.id)
    req = r.json()
    # مراجع آخر لا يتصرف في طلب مسند لغيره
    assert act(reviewer, req, "mark_deficient", expect=403)["detail"] == "الطلب مسند إلى موظف آخر"
    c2 = TestClient(app)
    login(c2, "reviewer2")
    req = satisfy_all(c2, req)
    req = act(c2, req, "mark_complete")
    assert req["assigned_to"] is None  # مرحلة جديدة ← إسناد جديد
    assert manager.get("/api/requests", params={"unassigned": True}).json()["total"] == 1


def test_assign_respects_separation(make_user, app, clerk, reviewer, manager, db):
    co, _ = make_ready_company(db, clerk, reviewer, manager)
    mixed = make_user("mixed-cr", ["registration_clerk", "document_reviewer"])
    c = TestClient(app)
    login(c, "mixed-cr")
    req = act(c, new_request(c, co["id"]), "submit")
    r = manager.post(f"/api/requests/{req['id']}/assign", json={"version": req["version"], "user_id": str(mixed.id)})
    assert r.status_code == 422 and "فصل المهام" in r.json()["detail"]


# ---------- الإيقاف ----------

def test_suspend_and_resume_return_to_previous_state(clerk, reviewer, manager, db):
    co, _ = make_ready_company(db, clerk, reviewer, manager)
    req = act(clerk, new_request(clerk, co["id"]), "submit")
    act(clerk, req, "suspend", expect=403)
    act(manager, req, "suspend", expect=422, comment="")
    req = act(manager, req, "suspend", comment="بانتظار رد الجهة المختصة")
    assert req["status"] == "suspended" and req["suspended_from"] == "under_review"
    act(reviewer, req, "mark_complete", expect=409)
    req = act(manager, req, "resume", comment="وصل الرد")
    assert req["status"] == "under_review" and req["suspended_from"] is None


# ---------- قيود عامة ----------

def test_one_active_request_per_company(clerk, reviewer, manager, db):
    co, _ = make_ready_company(db, clerk, reviewer, manager)
    req = new_request(clerk, co["id"])
    new_request(clerk, co["id"], expect=409)
    req = act(clerk, req, "submit")
    act(reviewer, req, "reject", comment="بيانات غير مطابقة")
    second = new_request(clerk, co["id"])
    assert second["request_no"].endswith("000002")


def test_optimistic_lock(clerk, reviewer, manager, db):
    co, _ = make_ready_company(db, clerk, reviewer, manager)
    req = new_request(clerk, co["id"])
    act(clerk, req, "submit")
    res = act(reviewer, req, "mark_deficient", expect=409)  # نسخة قديمة
    assert "مستخدم آخر" in res["detail"]


def test_workflow_events_are_immutable(clerk, reviewer, manager, db):
    co, _ = make_ready_company(db, clerk, reviewer, manager)
    new_request(clerk, co["id"])
    for stmt in ("UPDATE workflow_events SET comment = 'x'", "DELETE FROM workflow_events"):
        with pytest.raises(Exception, match="append-only"):
            db.execute(text(stmt))
            db.flush()
        db.rollback()


def test_cannot_request_for_deleted_company(clerk, manager, db):
    co = clerk.post("/api/companies", json={"legal_name": "شركة ستُحذف"}).json()["company"]
    manager.request("DELETE", f"/api/companies/{co['id']}", json={"version": co["version"], "reason": "اختبار"})
    new_request(clerk, co["id"], expect=404)


@pytest.mark.parametrize("role", list(ROLES))
def test_request_permission_matrix(as_role, clerk, role):
    co = clerk.post("/api/companies", json={"legal_name": f"شركة صلاحيات {role}"}).json()["company"]
    c = as_role(role)
    perms = set(ROLES[role]["permissions"])
    assert c.get("/api/requests").status_code == (200 if "requests.view" in perms else 403)
    assert c.post("/api/requests", json={"company_id": co["id"]}).status_code == (
        201 if "requests.create" in perms else 403)
