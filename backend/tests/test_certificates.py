import hashlib
import io
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import select, text

from app.core.time import today_local
from app.models import AuditLog, Certificate, CertificateEvent, CompanyDocument, RegistrationRequest, WorkflowEvent
from app.services import certificates as certsvc
from tests.conftest import login
from tests.test_requests import act, make_ready_company, new_request, satisfy_all

REASON = "قرار المدير العام رقم 12/2026"
FORMAT = "LJOC-REG-{year}-{seq:06d}"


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


@pytest.fixture
def issuer(as_role):
    return as_role("certificate_issuer")


@pytest.fixture
def tokens(monkeypatch):
    """رموز تحقق معروفة للاختبار (الرمز الحقيقي لا يُخزَّن إلا بصمته)."""
    issued: list[str] = []

    def fake(n):
        t = f"test-token-{len(issued):03d}-" + "x" * 30
        issued.append(t)
        return t
    monkeypatch.setattr(certsvc.secrets, "token_urlsafe", fake)
    return issued


def configure(manager, months=12, fmt=FORMAT):
    for key, value in (("certificate.validity_months", months), ("certificate.serial_format", fmt)):
        r = manager.put(f"/api/settings/{key}", json={"value": value, "reason": REASON})
        assert r.status_code == 200, r.text


def approved_request(db, clerk, reviewer, approver, manager, name="شركة الشهادة", request_type="new",
                     requirement=True):
    if request_type == "new":
        co, _ = make_ready_company(db, clerk, reviewer, manager, name=name, requirement=requirement)
        company_id = co["id"]
    else:
        company_id = name  # يمرر معرف الشركة مباشرة
    r = clerk.post("/api/requests", json={"company_id": company_id, "request_type": request_type})
    assert r.status_code == 201, r.text
    req = act(clerk, r.json(), "submit")
    req = satisfy_all(reviewer, req)
    req = act(reviewer, req, "mark_complete")
    return act(approver, req, "approve", comment="معتمد")


def issue(c, req, expect=201):
    r = c.post("/api/certificates", json={"request_id": req["id"], "version": req["version"]})
    assert r.status_code == expect, r.text
    return r.json()


def pdf_text(c, cert) -> str:
    r = c.get(f"/api/certificates/{cert['id']}/pdf")
    assert r.status_code == 200, r.text
    return "".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)


# ---------- منع الإصدار قبل القرار الإداري ----------

def test_issuance_blocked_until_management_sets_validity_and_serial_format(
        clerk, reviewer, approver, manager, issuer, db):
    req = approved_request(db, clerk, reviewer, approver, manager)
    assert req["status"] == "approved"
    assert req["allowed_actions"] == []  # المعتمد لا يملك الإصدار
    seen = issuer.get(f"/api/requests/{req['id']}").json()
    assert "issue_certificate" in seen["allowed_actions"]
    problems = seen["readiness_problems"]
    assert any("مدة صلاحية الشهادة غير مضبوطة" in p for p in problems)
    assert any("صيغة الرقم المتسلسل" in p for p in problems)
    r = issue(issuer, req, expect=409)
    assert r["detail"]["message"] == "لا يمكن إصدار الشهادة"
    assert db.scalar(select(Certificate.id)) is None
    # ضبط المدة وحدها لا يكفي
    assert manager.put("/api/settings/certificate.validity_months",
                       json={"value": 12, "reason": REASON}).status_code == 200
    r = issue(issuer, req, expect=409)
    assert [p for p in r["detail"]["problems"] if "صيغة" in p]
    configure(manager)
    assert issuer.get(f"/api/requests/{req['id']}").json()["readiness_problems"] == []
    issue(issuer, req)


def test_issuance_blocked_without_public_base_url(clerk, reviewer, approver, manager, issuer, db, monkeypatch):
    from app.core.config import get_settings
    configure(manager)
    req = approved_request(db, clerk, reviewer, approver, manager)
    monkeypatch.delenv("PUBLIC_BASE_URL")
    get_settings.cache_clear()
    assert any("PUBLIC_BASE_URL" in p for p in issue(issuer, req, expect=409)["detail"]["problems"])


# ---------- الإصدار ----------

def test_issue_certificate_full(clerk, reviewer, approver, manager, issuer, db, tokens):
    configure(manager, months=12)
    req = approved_request(db, clerk, reviewer, approver, manager, name="شركة الإخوة للخدمات النفطية")
    cert = issue(issuer, req)
    year, today = today_local().year, today_local()
    assert cert["serial_no"] == f"LJOC-REG-{year}-000001"
    assert cert["issue_date"] == today.isoformat()
    assert cert["expiry_date"] == certsvc.add_months(today, 12).isoformat()
    assert cert["validity_months"] == 12
    assert cert["status"] == "issued" and cert["display_status"] == "valid"
    assert cert["display_status_ar"] == "سارية"
    assert cert["company_name_snapshot"] == "شركة الإخوة للخدمات النفطية"
    assert cert["data_snapshot"]["request_no"] == req["request_no"]
    assert cert["data_snapshot"]["categories"] == ["خدمات نفطية"]
    assert [e["type"] for e in cert["events"]] == ["issued"]
    assert set(cert["allowed_actions"]) == {"download", "revoke", "replace"}

    r = issuer.get(f"/api/requests/{req['id']}").json()
    assert r["status"] == "certificate_issued" and r["status_ar"] == "شهادة صادرة"
    assert r["allowed_actions"] == []
    assert r["certificates"] == [{"id": cert["id"], "serial_no": cert["serial_no"], "status": "valid",
                                  "status_ar": "سارية"}]
    ev = r["events"][-1]
    assert (ev["action"], ev["from_status"], ev["to_status"]) == ("issue_certificate", "approved",
                                                                   "certificate_issued")
    entry = db.scalars(select(AuditLog).where(AuditLog.action == "certificate.issue")).one()
    assert entry.details["serial_no"] == cert["serial_no"] and entry.details["pdf_sha256"] == cert["pdf_sha256"]

    # ملف PDF: عربي ونصه قابل للاستخراج، ويحمل الرقم والاسم والتواريخ وعلامة النسخة التجريبية
    content = issuer.get(f"/api/certificates/{cert['id']}/pdf").content
    assert content.startswith(b"%PDF-") and hashlib.sha256(content).hexdigest() == cert["pdf_sha256"]
    reader = PdfReader(io.BytesIO(content))
    assert len(reader.pages) == 1
    txt = reader.pages[0].extract_text()
    for needle in ("شهادة تسجيل شركة", "شركة الإخوة للخدمات النفطية", cert["serial_no"], cert["expiry_date"],
                   req["request_no"], "نسخة تجريبية"):
        assert needle in txt, needle
    # رمز التحقق لا يُخزَّن، بل بصمته فقط
    row = db.get(Certificate, uuid.UUID(cert["id"]))
    assert row.verify_token_sha256 == hashlib.sha256(tokens[0].encode()).hexdigest()
    assert tokens[0].encode() not in str(db.execute(text("SELECT * FROM certificates")).all()).encode()


def test_serials_are_sequential_and_continue_without_year_when_format_has_none(
        clerk, reviewer, approver, manager, issuer, db):
    configure(manager, fmt="CERT/{seq:04d}")
    a = issue(issuer, approved_request(db, clerk, reviewer, approver, manager, name="شركة أ"))
    b = issue(issuer, approved_request(db, clerk, reviewer, approver, manager, name="شركة ب",
                                       requirement=False))
    assert (a["serial_no"], b["serial_no"]) == ("CERT/0001", "CERT/0002")
    assert db.execute(text("SELECT year, last_value FROM certificate_sequences")).all() == [(0, 2)]


def test_issue_requires_approved_status_and_permission(clerk, reviewer, approver, manager, issuer, db):
    configure(manager)
    co, _ = make_ready_company(db, clerk, reviewer, manager)
    req = act(clerk, new_request(clerk, co["id"]), "submit")
    r = issue(issuer, req, expect=409)
    assert r["detail"].startswith("لا يمكن «إصدار الشهادة»")
    for c in (clerk, reviewer, approver, manager):
        issue(c, req, expect=403)
    assert issuer.post("/api/certificates", json={"request_id": str(uuid.uuid4()), "version": 1}).status_code == 404
    # رقم نسخة قديم
    req = satisfy_all(reviewer, req)
    req = act(approver, act(reviewer, req, "mark_complete"), "approve")
    assert issuer.post("/api/certificates", json={"request_id": req["id"], "version": req["version"] - 1}
                       ).status_code == 409


def test_approver_cannot_issue_the_request_they_approved(make_user, app, clerk, reviewer, manager, db):
    configure(manager)
    make_user("ai", ["approver", "certificate_issuer"])
    ai = TestClient(app)
    login(ai, "ai")
    co, _ = make_ready_company(db, clerk, reviewer, manager)
    req = satisfy_all(reviewer, act(clerk, new_request(clerk, co["id"]), "submit"))
    req = act(ai, act(reviewer, req, "mark_complete"), "approve")
    assert "issue_certificate" not in req["allowed_actions"]
    r = issue(ai, req, expect=403)
    assert "فصل المهام" in r["detail"] and "الاعتماد" in r["detail"]
    # الإسناد إليه ممنوع كذلك
    ai_id = db.scalar(text("SELECT id FROM users WHERE username='ai'"))
    r = manager.post(f"/api/requests/{req['id']}/assign", json={"version": req["version"], "user_id": str(ai_id)})
    assert r.status_code == 422 and "فصل المهام" in r.json()["detail"]


def test_assignment_at_issue_stage(make_user, app, clerk, reviewer, approver, manager, issuer, users, db):
    configure(manager)
    req = approved_request(db, clerk, reviewer, approver, manager)
    make_user("issuer2", ["certificate_issuer"])
    i2 = TestClient(app)
    login(i2, "issuer2")
    r = manager.post(f"/api/requests/{req['id']}/assign",
                     json={"version": req["version"], "user_id": str(users["certificate_issuer"].id)})
    assert r.status_code == 200, r.text
    req = r.json()
    assert "issue_certificate" not in i2.get(f"/api/requests/{req['id']}").json()["allowed_actions"]
    assert issue(i2, req, expect=403)["detail"] == "الطلب مسند إلى موظف آخر"
    # لا يُسند إلى من لا يملك صلاحية الإصدار
    r = manager.post(f"/api/requests/{req['id']}/assign",
                     json={"version": req["version"], "user_id": str(users["approver"].id)})
    assert r.status_code == 422
    issue(issuer, req)
    assert issuer.get(f"/api/requests/{req['id']}").json()["assigned_to"] is None


def test_readiness_rechecked_at_issuance(clerk, reviewer, approver, manager, issuer, db):
    """مستند انتهى بعد الاعتماد يمنع الإصدار."""
    configure(manager)
    req = approved_request(db, clerk, reviewer, approver, manager)
    doc = db.scalars(select(CompanyDocument)).one()
    doc.expiry_date = today_local() - timedelta(days=1)
    db.commit()
    problems = issue(issuer, req, expect=409)["detail"]["problems"]
    assert problems == ["المستند «الرخصة» حالته الآن «منتهٍ»"]


def test_new_request_blocked_while_company_holds_valid_certificate_but_renewal_allowed(
        clerk, reviewer, approver, manager, issuer, db):
    configure(manager)
    first = approved_request(db, clerk, reviewer, approver, manager)
    cert = issue(issuer, first)
    company_id = cert["company_id"]
    r = clerk.post("/api/requests", json={"company_id": company_id})
    req = satisfy_all(reviewer, act(clerk, r.json(), "submit"))
    req = act(approver, act(reviewer, req, "mark_complete"), "approve")
    problems = issue(issuer, req, expect=409)["detail"]["problems"]
    assert problems == [f"للشركة شهادة سارية رقم {cert['serial_no']} حتى {cert['expiry_date']}: "
                        "لتصحيحها استخدم الاستبدال، ولتجديدها أنشئ طلب تجديد"]
    # يُغلق الطلب الجديد (لا انتقال رفض من «معتمد»، فيُغلق مباشرة لغرض الاختبار) ويُفتح طلب تجديد
    db.get(RegistrationRequest, uuid.UUID(req["id"])).status = "rejected"
    db.commit()
    renewal = approved_request(db, clerk, reviewer, approver, manager, name=company_id, request_type="renewal")
    new = issue(issuer, renewal)
    assert new["serial_no"].endswith("000002")
    # الشهادة السابقة تبقى كما هي حتى تنتهي
    assert issuer.get(f"/api/certificates/{cert['id']}").json()["display_status"] == "valid"


# ---------- الثبات: لا تعديل ولا حذف ----------

def test_certificate_rows_are_immutable_in_database(clerk, reviewer, approver, manager, issuer, db):
    configure(manager)
    cert = issue(issuer, approved_request(db, clerk, reviewer, approver, manager))
    cid = uuid.UUID(cert["id"]).hex if db.bind.dialect.name == "sqlite" else cert["id"]
    for stmt in ("UPDATE certificates SET serial_no = 'X-1' WHERE id = :id",
                 "UPDATE certificates SET expiry_date = '2099-01-01' WHERE id = :id",
                 "UPDATE certificates SET company_name_snapshot = 'اسم آخر' WHERE id = :id",
                 "UPDATE certificates SET pdf_sha256 = 'ab' WHERE id = :id",
                 "UPDATE certificates SET data_snapshot = '{}' WHERE id = :id",
                 "UPDATE certificates SET version = version + 1 WHERE id = :id",
                 "DELETE FROM certificates WHERE id = :id",
                 "UPDATE certificate_events SET reason = 'x' WHERE certificate_id = :id",
                 "DELETE FROM certificate_events WHERE certificate_id = :id"):
        with pytest.raises(Exception, match="immutable|cannot be deleted|append-only"):
            db.execute(text(stmt), {"id": cid})
        db.rollback()
    if db.bind.dialect.name == "postgresql":
        for t in ("certificates", "certificate_events"):
            with pytest.raises(Exception, match="truncate|append-only"):
                db.execute(text(f"TRUNCATE {t} CASCADE"))
            db.rollback()
    # بعد الإلغاء لا يُسمح بأي تغيير آخر حتى في الحالة
    r = issuer.post(f"/api/certificates/{cert['id']}/revoke", json={"version": cert["version"], "reason": REASON})
    assert r.status_code == 200
    with pytest.raises(Exception, match="immutable"):
        db.execute(text("UPDATE certificates SET status = 'issued', status_reason = NULL WHERE id = :id"),
                   {"id": cid})
    db.rollback()
    assert db.get(Certificate, uuid.UUID(cert["id"])).serial_no == cert["serial_no"]


# ---------- الإلغاء ----------

def test_revoke_requires_reason_and_is_final(clerk, reviewer, approver, manager, issuer, db, tokens):
    configure(manager)
    cert = issue(issuer, approved_request(db, clerk, reviewer, approver, manager))
    url = f"/api/certificates/{cert['id']}/revoke"
    assert issuer.post(url, json={"version": cert["version"], "reason": "قصير"}).status_code == 422
    assert issuer.post(url, json={"version": cert["version"] + 1, "reason": REASON}).status_code == 409
    for c in (clerk, reviewer, approver, manager):
        assert c.post(url, json={"version": cert["version"], "reason": REASON}).status_code == 403
    r = issuer.post(url, json={"version": cert["version"], "reason": REASON})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["status"], out["display_status_ar"], out["status_reason"]) == ("revoked", "ملغاة", REASON)
    assert out["allowed_actions"] == ["download"] and out["days_left"] is None
    assert [e["type"] for e in out["events"]] == ["issued", "revoked"]
    again = issuer.post(url, json={"version": out["version"], "reason": REASON})
    assert again.status_code == 409 and "ملغاة" in again.json()["detail"]
    assert issuer.post(f"/api/certificates/{cert['id']}/replace",
                       json={"version": out["version"], "reason": REASON}).status_code == 409
    assert db.scalars(select(AuditLog).where(AuditLog.action == "certificate.revoke")).one().details["reason"] == REASON
    ev = db.scalars(select(WorkflowEvent).where(WorkflowEvent.action == "revoke_certificate")).one()
    assert ev.comment == REASON
    # التحقق يعرض الإلغاء
    v = issuer.get(f"/api/verify/{tokens[0]}").json()
    assert (v["status"], v["status_ar"]) == ("revoked", "ملغاة")


# ---------- الاستبدال (التصحيح) ----------

def test_replace_after_correction_keeps_expiry_and_links_both(clerk, reviewer, approver, manager, issuer, db, tokens):
    configure(manager)
    cert = issue(issuer, approved_request(db, clerk, reviewer, approver, manager, name="شركة بإسم خاطئ"))
    # التصحيح يمر عبر تعديل سجل الشركة ثم اعتماده من مراجع البيانات
    co = clerk.get(f"/api/companies/{cert['company_id']}").json()
    co = clerk.patch(f"/api/companies/{co['id']}", json={"version": co["version"], "legal_name": "شركة باسم صحيح"}
                     ).json()["company"]
    assert co["record_status"] == "pending_review"
    r = issuer.post(f"/api/certificates/{cert['id']}/replace", json={"version": cert["version"], "reason": REASON})
    assert r.status_code == 409
    assert r.json()["detail"]["problems"] == [
        "بيانات الشركة لم تُعتمد بعد من مراجع البيانات: يُصحَّح السجل ويُعتمد أولاً"]
    assert reviewer.post(f"/api/companies/{co['id']}/verify", json={"version": co["version"]}).status_code == 200
    assert issuer.post(f"/api/certificates/{cert['id']}/replace",
                       json={"version": cert["version"], "reason": "قصير"}).status_code == 422
    r = issuer.post(f"/api/certificates/{cert['id']}/replace", json={"version": cert["version"], "reason": REASON})
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["serial_no"] != cert["serial_no"] and new["serial_no"].endswith("000002")
    assert new["company_name_snapshot"] == "شركة باسم صحيح"
    assert new["expiry_date"] == cert["expiry_date"]  # الاستبدال لا يمدد الصلاحية
    assert new["validity_months"] == cert["validity_months"]
    assert new["replaces_id"] == cert["id"] and new["data_snapshot"]["replaces_serial_no"] == cert["serial_no"]
    old = issuer.get(f"/api/certificates/{cert['id']}").json()
    assert (old["status"], old["display_status_ar"], old["replaced_by_id"]) == ("replaced", "مستبدلة", new["id"])
    assert old["company_name_snapshot"] == "شركة بإسم خاطئ"  # القديمة كما صدرت
    assert [e["type"] for e in old["events"]] == ["issued", "replaced"]
    txt = pdf_text(issuer, new)
    assert "شركة باسم صحيح" in txt and cert["serial_no"] in txt and "تحل هذه الشهادة محل" in txt
    v = issuer.get(f"/api/verify/{tokens[0]}").json()
    assert (v["status"], v["replaced_by_serial_no"], v["company_name"]) == ("replaced", new["serial_no"],
                                                                           "شركة بإسم خاطئ")
    assert issuer.get(f"/api/verify/{tokens[1]}").json()["status"] == "valid"
    # لا تُستبدل المستبدلة
    assert issuer.post(f"/api/certificates/{cert['id']}/replace",
                       json={"version": old["version"], "reason": REASON}).status_code == 409


def test_replace_blocked_by_separation_and_open_duplicates(make_user, app, clerk, reviewer, manager, issuer, db):
    configure(manager)
    make_user("ai2", ["approver", "certificate_issuer"])
    ai = TestClient(app)
    login(ai, "ai2")
    co, _ = make_ready_company(db, clerk, reviewer, manager, name="شركة الواحة للتجارة")
    req = satisfy_all(reviewer, act(clerk, new_request(clerk, co["id"]), "submit"))
    req = act(ai, act(reviewer, req, "mark_complete"), "approve")
    cert = issue(issuer, req)
    r = ai.post(f"/api/certificates/{cert['id']}/replace", json={"version": cert["version"], "reason": REASON})
    assert r.status_code == 403 and "فصل المهام" in r.json()["detail"]
    # اشتباه تكرار مفتوح يمنع الاستبدال
    clerk.post("/api/companies", json={"legal_name": "شركة الواحة للتجارة"})
    r = issuer.post(f"/api/certificates/{cert['id']}/replace", json={"version": cert["version"], "reason": REASON})
    assert r.status_code == 409 and any("تكرار" in p for p in r.json()["detail"]["problems"])


# ---------- الانتهاء ----------

def test_expired_status_is_computed_and_blocks_replacement(clerk, reviewer, approver, manager, issuer, db,
                                                           monkeypatch, tokens):
    configure(manager, months=1)
    cert = issue(issuer, approved_request(db, clerk, reviewer, approver, manager))
    later = date.fromisoformat(cert["expiry_date"]) + timedelta(days=1)
    import app.api.routes.certificates as routes
    monkeypatch.setattr(certsvc, "today_local", lambda now=None: later)
    monkeypatch.setattr(routes, "today_local", lambda now=None: later)
    c = issuer.get(f"/api/certificates/{cert['id']}").json()
    assert (c["display_status"], c["display_status_ar"]) == ("expired", "منتهية")
    assert "replace" not in c["allowed_actions"]
    assert issuer.get("/api/certificates?status=expired").json()["total"] == 1
    assert issuer.get("/api/certificates?status=valid").json()["total"] == 0
    r = issuer.post(f"/api/certificates/{cert['id']}/replace", json={"version": cert["version"], "reason": REASON})
    assert r.status_code == 409 and any("طلب تجديد" in p for p in r.json()["detail"]["problems"])
    assert issuer.get(f"/api/verify/{tokens[0]}").json()["status"] == "expired"


# ---------- التنزيل والسلامة ----------

def test_download_headers_events_and_integrity_check(clerk, reviewer, approver, manager, issuer, db):
    configure(manager)
    cert = issue(issuer, approved_request(db, clerk, reviewer, approver, manager))
    url = f"/api/certificates/{cert['id']}/pdf"
    assert approver.get(url).status_code == 403  # يرى الشهادة ولا ينزلها
    assert approver.get(f"/api/certificates/{cert['id']}").status_code == 200
    r = manager.get(url)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == f'attachment; filename="certificate-{cert["serial_no"]}.pdf"'
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"
    assert r.headers["x-certificate-sha256"] == cert["pdf_sha256"]
    events = issuer.get(f"/api/certificates/{cert['id']}").json()["events"]
    assert [(e["type"], e["actor_username"]) for e in events] == [("issued", "certificate-issuer"),
                                                                  ("downloaded", "department-manager")]
    # عبث بالملف على القرص
    from app.storage import get_storage
    path = Path(get_storage().root) / db.get(Certificate, uuid.UUID(cert["id"])).pdf_storage_key
    path.chmod(0o600)
    path.write_bytes(path.read_bytes() + b"tampered")
    r = manager.get(url)
    assert r.status_code == 500 and "بصمته" in r.json()["detail"]
    assert db.scalars(select(AuditLog).where(AuditLog.action == "certificate.integrity_failure")).one().outcome \
        == "failure"


def test_failed_issuance_leaves_no_orphan_file(clerk, reviewer, approver, manager, issuer, db, monkeypatch):
    configure(manager)
    req = approved_request(db, clerk, reviewer, approver, manager)
    import app.api.routes.certificates as routes

    def boom(*a, **k):
        raise RuntimeError("simulated failure after the PDF was stored")
    monkeypatch.setattr(routes.audit, "record", boom)
    from app.storage import get_storage
    root = Path(get_storage().root)
    before = {p for p in root.rglob("*") if p.is_file()}
    with pytest.raises(RuntimeError):
        issuer.post("/api/certificates", json={"request_id": req["id"], "version": req["version"]})
    assert {p for p in root.rglob("*") if p.is_file()} == before
    db.expire_all()
    assert db.scalar(select(Certificate.id)) is None
    assert db.get(RegistrationRequest, uuid.UUID(req["id"])).status == "approved"
    # الرقم المتسلسل لم يُستهلك (المعاملة أُلغيت كلها)
    monkeypatch.undo()
    configure(manager)
    assert issue(issuer, issuer.get(f"/api/requests/{req['id']}").json())["serial_no"].endswith("000001")


# ---------- التحقق عبر QR ----------

def test_verification_scope(clerk, reviewer, approver, manager, issuer, db, client, tokens):
    configure(manager)
    cert = issue(issuer, approved_request(db, clerk, reviewer, approver, manager))
    # افتراضياً لمستخدمي المنظومة فقط
    assert client.get(f"/api/verify/{tokens[0]}").status_code == 401
    v = clerk.get(f"/api/verify/{tokens[0]}")
    assert v.status_code == 200
    assert v.json() == {"serial_no": cert["serial_no"], "company_name": cert["company_name_snapshot"],
                        "issue_date": cert["issue_date"], "expiry_date": cert["expiry_date"], "status": "valid",
                        "status_ar": "سارية", "replaced_by_serial_no": None}
    # تغيير النطاق قرار إداري بسبب موثق
    assert manager.put("/api/settings/certificate.verification_scope", json={"value": "anonymous"}).status_code == 422
    assert manager.put("/api/settings/certificate.verification_scope",
                       json={"value": "anonymous", "reason": REASON}).status_code == 200
    assert client.get(f"/api/verify/{tokens[0]}").status_code == 200
    assert client.get("/api/verify/" + "y" * 43).status_code == 404
    assert client.get("/api/verify/short").status_code == 404
    events = db.scalars(select(CertificateEvent).where(CertificateEvent.type == "verified")).all()
    assert len(events) == 2 and events[1].actor_id is None
    assert db.scalars(select(AuditLog).where(AuditLog.action == "certificate.verify",
                                             AuditLog.outcome == "failure")).all()


# ---------- البحث ----------

def test_list_and_search(clerk, reviewer, approver, manager, issuer, db):
    configure(manager)
    a = issue(issuer, approved_request(db, clerk, reviewer, approver, manager, name="شركة النخيل"))
    b = issue(issuer, approved_request(db, clerk, reviewer, approver, manager, name="شركة الزيتون",
                                       requirement=False))
    issuer.post(f"/api/certificates/{b['id']}/revoke", json={"version": b["version"], "reason": REASON})
    page = issuer.get("/api/certificates").json()
    assert page["total"] == 2 and [i["serial_no"] for i in page["items"]] == [b["serial_no"], a["serial_no"]]
    assert [i["id"] for i in issuer.get("/api/certificates?q=النخيل").json()["items"]] == [a["id"]]
    assert [i["id"] for i in issuer.get(f"/api/certificates?q={a['serial_no']}").json()["items"]] == [a["id"]]
    assert [i["id"] for i in issuer.get("/api/certificates?status=revoked").json()["items"]] == [b["id"]]
    assert [i["id"] for i in issuer.get("/api/certificates?status=valid").json()["items"]] == [a["id"]]
    assert issuer.get(f"/api/certificates?company_id={a['company_id']}").json()["total"] == 1
    assert issuer.get("/api/certificates?expiring_within_days=400").json()["total"] == 1
    assert issuer.get("/api/certificates?expiring_within_days=30").json()["total"] == 0
    assert clerk.get("/api/certificates").status_code == 403


# ---------- وحدات ----------

@pytest.mark.parametrize("d,months,expected", [
    (date(2026, 1, 31), 1, date(2026, 2, 28)),
    (date(2028, 1, 31), 1, date(2028, 2, 29)),
    (date(2026, 12, 21), 12, date(2027, 12, 21)),
    (date(2026, 11, 30), 3, date(2027, 2, 28)),
    (date(2026, 5, 15), 24, date(2028, 5, 15)),
])
def test_add_months(d, months, expected):
    assert certsvc.add_months(d, months) == expected


def test_serial_format_language():
    assert certsvc.format_serial("LJOC-REG-{year}-{seq:06d}", 2026, 123) == "LJOC-REG-2026-000123"
    assert certsvc.format_serial("{seq}", 2026, 7) == "7"
    assert certsvc.format_serial("شهادة-{seq:03d}/{year}", 2027, 5) == "شهادة-005/2027"
    for bad in ("{seq!r}", "{seq.real}", "{0}", "{year}", "{seq}{{", "{seq:x}", "a b {seq}", "{seq}<script>"):
        with pytest.raises(ValueError):
            certsvc.validate_serial_format(bad)


def test_pdf_escapes_values_and_never_fetches_external_resources():
    from app.services.certificate_pdf import build_html, render_certificate_pdf
    snap = {"legal_name": '<img src="http://evil.example/x.png">', "request_no": "REQ-1", "request_type": "new"}
    html = build_html(serial_no="S-1", snapshot=snap, issue_date=date(2026, 1, 1), expiry_date=date(2027, 1, 1),
                      verify_url="https://registry.test/verify/t", statement="<script>x</script>", test_copy=False)
    assert "<img" not in html and "<script>" not in html and "&lt;img" in html
    pdf = render_certificate_pdf(serial_no="S-1", snapshot=snap, issue_date=date(2026, 1, 1),
                                 expiry_date=date(2027, 1, 1), verify_url="https://registry.test/verify/t",
                                 statement=None, test_copy=False)
    txt = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert "نسخة تجريبية" not in txt and "evil.example" in txt
