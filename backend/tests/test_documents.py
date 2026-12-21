import hashlib
import os
import socket
import stat
import struct
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from app.core.time import today_local
from app.models import AuditLog, Category, CompanyDocument, DocumentType, DocumentVersion, SystemSetting
from app.rbac.matrix import INITIAL_DOCUMENT_TYPES, ROLES
from app.services.documents import STATUSES, compute_status

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


@pytest.fixture
def clerk(as_role):
    return as_role("registration_clerk")


@pytest.fixture
def reviewer(as_role):
    return as_role("document_reviewer")


@pytest.fixture
def manager(as_role):
    return as_role("department_manager")


@pytest.fixture
def company(clerk):
    r = clerk.post("/api/companies", json={"legal_name": "شركة الاختبار للمستندات"})
    assert r.status_code == 201
    return r.json()["company"]


def type_id(db, code):
    return str(db.scalar(select(DocumentType.id).where(DocumentType.code == code)))


def upload(c, company_id, type_id_, content=PDF, name="سجل تجاري.pdf", expect=201, **fields):
    files = {"file": (name, content, "application/octet-stream")} if content is not None else None
    r = c.post(f"/api/companies/{company_id}/documents", data={"document_type_id": type_id_, **fields}, files=files)
    assert r.status_code == expect, r.text
    return r.json()


def storage_files(tmp_path):
    root = tmp_path / "uploads"
    return [p for p in root.rglob("*") if p.is_file()] if root.exists() else []


# ---------- القاموس والمتطلبات ----------

def test_seeded_types_only_from_inventory_and_no_requirements(clerk, db):
    types = clerk.get("/api/document-types").json()
    assert {t["code"] for t in types} == {t["code"] for t in INITIAL_DOCUMENT_TYPES}
    assert all(t["origin"] == "inventory" for t in types)
    for cat in db.scalars(select(Category)):
        assert clerk.get(f"/api/categories/{cat.id}/requirements").json() == []


def test_manage_types_and_requirements(clerk, manager, db, company):
    body = {"code": "tax_certificate", "name_ar": "شهادة سداد ضريبي", "allowed_mime": ["application/pdf"]}
    assert clerk.post("/api/document-types", json=body).status_code == 403
    r = manager.post("/api/document-types", json=body)
    assert r.status_code == 201, r.text
    assert manager.post("/api/document-types", json=body).status_code == 409
    assert manager.post("/api/document-types", json={**body, "code": "x_y", "name_ar": "س ص",
                                                      "allowed_mime": ["text/html"]}).status_code == 422
    oil = str(db.scalar(select(Category.id).where(Category.code == "oil_services")))
    reqs = [{"document_type_id": r.json()["id"], "is_mandatory": True},
            {"document_type_id": type_id(db, "license"), "is_mandatory": False}]
    assert clerk.put(f"/api/categories/{oil}/requirements", json=reqs).status_code == 403
    r = manager.put(f"/api/categories/{oil}/requirements", json=reqs)
    assert r.status_code == 200 and len(r.json()) == 2
    assert manager.put(f"/api/categories/{oil}/requirements", json=reqs + reqs[:1]).status_code == 422
    # الشركة في التصنيف ← تظهر متطلباته ونواقصه
    clerk.patch(f"/api/companies/{company['id']}", json={"version": company["version"], "category_ids": [oil]})
    out = clerk.get(f"/api/companies/{company['id']}/documents").json()
    assert {(x["document_type"]["code"], x["is_mandatory"], x["status"]) for x in out["requirements"]} == {
        ("tax_certificate", True, "not_attached"), ("license", False, "not_attached")}
    assert out["missing_mandatory"] == 1
    assert "category.requirements_set" in set(db.scalars(select(AuditLog.action)))


# ---------- الرفع والتخزين ----------

def test_upload_stores_safely_outside_webroot(clerk, company, db, tmp_path):
    d = upload(clerk, company["id"], type_id(db, "commercial_register"), doc_no="CR-55", issuer="السجل التجاري طرابلس",
               issue_date="2026-01-10", expiry_date="2027-01-09")
    assert d["status"] == "pending_review" and d["status_ar"] == "قيد المراجعة"
    v = d["versions"][0]
    assert v["version_no"] == 1 and v["mime"] == "application/pdf"
    assert v["sha256"] == hashlib.sha256(PDF).hexdigest()
    assert v["original_filename"] == "سجل تجاري.pdf"
    assert v["scan_status"] == "skipped"  # لا ماسح في بيئة الاختبار
    files = storage_files(tmp_path)
    assert len(files) == 1
    f = files[0]
    assert f.read_bytes() == PDF
    mode = stat.S_IMODE(f.stat().st_mode)
    assert not mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)  # الملف لا يُنفَّذ
    assert not mode & stat.S_IWOTH and not mode & stat.S_IROTH
    assert "سجل" not in str(f) and f.suffix == ""  # اسم عشوائي بلا امتداد
    key = db.scalar(select(DocumentVersion.storage_key))
    assert ".." not in key and len(key.rsplit("/", 1)[-1]) == 64


@pytest.mark.parametrize("content,name,code", [
    (b"MZ\x90\x00" + b"\x00" * 50, "ملف.pdf", "unknown_type"),           # تنفيذي بامتداد PDF
    (b"<html><script>alert(1)</script></html>", "x.pdf", "unknown_type"),
    (PNG, "صورة.pdf", "extension_mismatch"),                               # المحتوى PNG والامتداد PDF
    (PDF, "doc.exe", "extension_mismatch"),
    (PDF.replace(b"/Type /Catalog", b"/Type /Catalog /OpenAction << /S /JavaScript /JS (app.alert(1)) >>"),
     "js.pdf", "active_content"),
    (PDF.replace(b"/Type /Catalog", b"/Type /Catalog /AA << /O << /S /J#61vaScript >> >>"), "obf.pdf", "active_content"),
    (PDF.replace(b"/Type /Catalog", b"/Type /Catalog /Names << /EmbeddedFiles 2 0 R >>"), "emb.pdf", "active_content"),
    (PDF.replace(b"/Type /Catalog", b"/Type /Catalog /OpenAction << /S /Launch /F (cmd.exe) >>"), "l.pdf",
     "active_content"),
    (b"%PDF-1.4\ntruncated", "t.pdf", "corrupt"),
    (b"", "empty.pdf", "empty"),
])
def test_dangerous_or_mismatched_files_rejected(clerk, company, db, tmp_path, content, name, code):
    r = clerk.post(f"/api/companies/{company['id']}/documents",
                   data={"document_type_id": type_id(db, "license")},
                   files={"file": (name, content, "application/pdf")})
    assert r.status_code == 422, r.text
    assert storage_files(tmp_path) == []
    assert db.scalar(select(CompanyDocument.id)) is None
    log = db.scalars(select(AuditLog).where(AuditLog.action == "document.upload_rejected")).one()
    assert log.details["code"] == code and log.outcome == "denied"


def test_type_restricted_mime_and_size_limit(clerk, manager, company, db, tmp_path):
    r = manager.post("/api/document-types", json={"code": "pdf_only", "name_ar": "نوع PDF فقط",
                                                   "allowed_mime": ["application/pdf"], "max_size_mb": 1})
    tid = r.json()["id"]
    upload(clerk, company["id"], tid, content=PNG, name="a.png", expect=422)
    big = PDF[:-7] + b"0" * (1024 * 1024) + b"\n%%EOF\n"
    upload(clerk, company["id"], tid, content=big, name="big.pdf", expect=422)
    # الحد العام من الإعدادات أيضاً
    db.get(SystemSetting, "uploads.max_size_mb").value = 1
    db.commit()
    upload(clerk, company["id"], type_id(db, "license"), content=big, name="big.pdf", expect=422)
    assert storage_files(tmp_path) == []
    upload(clerk, company["id"], type_id(db, "license"), content=JPEG, name="رخصة.JPG")


def test_metadata_only_document_is_not_attached(clerk, company, db):
    d = upload(clerk, company["id"], type_id(db, "license"), content=None, doc_no="L-1")
    assert d["status"] == "not_attached" and d["versions"] == []


def test_one_active_document_per_type_and_date_validation(clerk, company, db):
    tid = type_id(db, "license")
    upload(clerk, company["id"], tid, content=None, issue_date="2026-05-01", expiry_date="2026-04-01", expect=422)
    upload(clerk, company["id"], tid, content=None, issue_date="not-a-date", expect=422)
    upload(clerk, company["id"], tid)
    upload(clerk, company["id"], tid, expect=409)


# ---------- فحص الفيروسات ----------

class FakeClamd:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        self.scanned = 0
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                buf = b""
                while not buf.endswith(b"\0") or len(buf) < 10:
                    buf += conn.recv(10 - len(buf) if len(buf) < 10 else 1)
                    if buf == b"zINSTREAM\0":
                        break
                data = b""
                while True:
                    n = struct.unpack("!L", self._exact(conn, 4))[0]
                    if n == 0:
                        break
                    data += self._exact(conn, n)
                self.scanned += 1
                conn.sendall(b"stream: Eicar-Test-Signature FOUND\0" if b"EICAR-STANDARD" in data else b"stream: OK\0")

    @staticmethod
    def _exact(conn, n):
        out = b""
        while len(out) < n:
            out += conn.recv(n - len(out))
        return out

    def close(self):
        self.sock.close()


@pytest.fixture
def clamd(monkeypatch, db_url):
    from app.core.config import get_settings
    srv = FakeClamd()
    monkeypatch.setenv("CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setenv("CLAMAV_PORT", str(srv.port))
    get_settings.cache_clear()
    yield srv
    srv.close()
    get_settings.cache_clear()


def test_clean_file_scanned(clamd, clerk, company, db):
    d = upload(clerk, company["id"], type_id(db, "license"))
    assert d["versions"][0]["scan_status"] == "clean" and clamd.scanned == 1


def test_infected_file_rejected_and_not_stored(clamd, clerk, company, db, tmp_path):
    # كما يكتشفه ClamAV الحقيقي: EICAR داخل stream في PDF (جُرّب على clamd 1.4)
    infected = (b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n2 0 obj\n<< /Length 68 >>\nstream\n" + EICAR +
                b"\nendstream\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n")
    upload(clerk, company["id"], type_id(db, "license"), content=infected, name="v.pdf", expect=422)
    assert storage_files(tmp_path) == []
    log = db.scalars(select(AuditLog).where(AuditLog.action == "document.upload_rejected")).one()
    assert log.details["code"] == "infected" and "Eicar" in log.details["signature"]


def test_scanner_unavailable_blocks_upload_unless_waived(monkeypatch, clerk, company, db, tmp_path):
    from app.core.config import get_settings
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # منفذ مغلق
    monkeypatch.setenv("CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setenv("CLAMAV_PORT", str(port))
    monkeypatch.setenv("CLAMAV_TIMEOUT_SECONDS", "2")
    get_settings.cache_clear()
    upload(clerk, company["id"], type_id(db, "license"), expect=503)
    assert storage_files(tmp_path) == []
    monkeypatch.setenv("ALLOW_UNSCANNED_UPLOADS", "true")
    get_settings.cache_clear()
    d = upload(clerk, company["id"], type_id(db, "license"))
    assert d["versions"][0]["scan_status"] == "skipped"


# ---------- المراجعة وفصل المهام والإصدارات ----------

def test_verify_reject_and_new_version_cycle(clerk, reviewer, company, db, tmp_path):
    tid = type_id(db, "commercial_register")
    future = (today_local() + timedelta(days=400)).isoformat()
    d = upload(clerk, company["id"], tid, expiry_date=future)
    assert clerk.post(f"/api/documents/{d['id']}/verify", json={"version": d["version"]}).status_code == 403
    r = reviewer.post(f"/api/documents/{d['id']}/reject", json={"version": d["version"], "reason": "الصورة غير واضحة"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    rej = r.json()
    assert reviewer.post(f"/api/documents/{d['id']}/verify", json={"version": rej["version"]}).status_code == 409
    # إصدار جديد ← يعود للمراجعة، والإصدار الأول باقٍ
    r = clerk.post(f"/api/documents/{d['id']}/versions", data={"version": rej["version"]},
                   files={"file": ("new.pdf", PDF + b"%v2\n%%EOF\n", "application/pdf")})
    assert r.status_code == 201, r.text
    d2 = r.json()
    assert [v["version_no"] for v in d2["versions"]] == [1, 2]
    assert d2["status"] == "pending_review" and d2["rejection_reason"] is None
    assert len(storage_files(tmp_path)) == 2
    r = reviewer.post(f"/api/documents/{d['id']}/verify", json={"version": d2["version"], "note": "مطابق"})
    assert r.status_code == 200 and r.json()["status"] == "valid"
    # تعديل تاريخ الانتهاء بعد الاعتماد ← يعود للمراجعة
    v = r.json()
    r = clerk.patch(f"/api/documents/{d['id']}", json={"version": v["version"], "expiry_date": "2030-01-01"})
    assert r.status_code == 200 and r.json()["status"] == "pending_review"
    # نسخة قديمة ← تعارض
    assert clerk.patch(f"/api/documents/{d['id']}", json={"version": v["version"], "doc_no": "x"}).status_code == 409


def test_reviewer_cannot_review_own_upload(make_user, app, db):
    from fastapi.testclient import TestClient

    from app.models import Role
    from tests.conftest import login
    # دور مخصص يجمع الرفع والمراجعة (لا يوجد في المصفوفة، لكن الخادم يمنعه على مستوى المستند أيضاً)
    u = make_user("mixed", ["registration_clerk", "document_reviewer"])
    assert {"documents.upload", "documents.verify"} <= u.permission_codes
    c = TestClient(app)
    login(c, "mixed")
    co = c.post("/api/companies", json={"legal_name": "شركة مختلطة"}).json()["company"]
    d = upload(c, co["id"], type_id(db, "license"))
    r = c.post(f"/api/documents/{d['id']}/verify", json={"version": d["version"]})
    assert r.status_code == 403
    assert Role  # noqa


def test_verify_requires_file(clerk, reviewer, company, db):
    d = upload(clerk, company["id"], type_id(db, "license"), content=None)
    assert reviewer.post(f"/api/documents/{d['id']}/verify", json={"version": d["version"]}).status_code == 409


def test_versions_are_immutable_in_database(clerk, company, db):
    upload(clerk, company["id"], type_id(db, "license"))
    with pytest.raises(Exception, match="append-only"):
        db.execute(text("UPDATE document_versions SET sha256 = 'x'"))
        db.flush()
    db.rollback()
    with pytest.raises(Exception, match="append-only"):
        db.execute(text("DELETE FROM document_versions"))
        db.flush()
    db.rollback()


# ---------- التنزيل ----------

def test_download_is_attachment_audited_and_integrity_checked(clerk, as_role, company, db, tmp_path):
    d = upload(clerk, company["id"], type_id(db, "license"), name="رخصة 2026.pdf")
    v = d["versions"][0]
    url = f"/api/documents/{d['id']}/versions/{v['id']}/download"
    cert = as_role("certificate_issuer")
    assert cert.get(url).status_code == 403  # لا يملك documents.view
    r = clerk.get(url)
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("attachment;")
    assert "filename*=UTF-8''" in r.headers["content-disposition"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in r.headers["content-security-policy"]
    assert "document.download" in set(db.scalars(select(AuditLog.action)))
    # نسخة أخرى للتحقق من رقم إصدار لا يخص المستند
    assert clerk.get(f"/api/documents/{d['id']}/versions/{uuid.uuid4()}/download").status_code == 404
    # عبث بالملف على القرص ← رفض وتسجيل
    f = storage_files(tmp_path)[0]
    os.chmod(f, 0o600)
    f.write_bytes(PDF + b"tampered")
    assert clerk.get(url).status_code == 500
    assert "document.integrity_failure" in set(db.scalars(select(AuditLog.action)))


# ---------- الحذف ----------

def test_soft_delete_keeps_versions(clerk, manager, company, db, tmp_path):
    d = upload(clerk, company["id"], type_id(db, "license"))
    body = {"version": d["version"], "reason": "رُفع على الشركة الخطأ"}
    assert clerk.request("DELETE", f"/api/documents/{d['id']}", json=body).status_code == 403
    assert manager.request("DELETE", f"/api/documents/{d['id']}", json=body).status_code == 204
    assert clerk.get(f"/api/documents/{d['id']}").status_code == 404
    assert manager.get(f"/api/documents/{d['id']}").status_code == 200
    assert db.query(DocumentVersion).count() == 1 and len(storage_files(tmp_path)) == 1
    # يمكن الآن إنشاء مستند جديد من النوع نفسه
    upload(clerk, company["id"], type_id(db, "license"))


# ---------- الحالات الآلية ----------

def _doc(status, expiry, has_expiry=True, files=1):
    return SimpleNamespace(versions=[object()] * files, verification_status=status, expiry_date=expiry,
                           document_type=SimpleNamespace(has_expiry=has_expiry))


@pytest.mark.parametrize("doc,expected", [
    (None, "not_attached"),
    (_doc("verified", date(2027, 1, 1), files=0), "not_attached"),
    (_doc("rejected", date(2030, 1, 1)), "rejected"),
    (_doc("pending", date(2030, 1, 1)), "pending_review"),
    (_doc("verified", None), "expiry_unset"),
    (_doc("verified", None, has_expiry=False), "valid"),
    (_doc("verified", date(2026, 6, 14)), "expired"),        # أمس
    (_doc("verified", date(2026, 6, 15)), "expiring_soon"),  # اليوم: لم ينتهِ بعد
    (_doc("verified", date(2026, 9, 13)), "expiring_soon"),  # بعد 90 يوماً بالضبط
    (_doc("verified", date(2026, 9, 14)), "valid"),          # بعد 91 يوماً
])
def test_compute_status_boundaries(doc, expected):
    assert compute_status(doc, date(2026, 6, 15), 90) == expected


def test_today_uses_tripoli_time():
    # 23:30 UTC = 01:30 من اليوم التالي في طرابلس (UTC+2)
    assert today_local(datetime(2026, 3, 31, 23, 30, tzinfo=UTC)) == date(2026, 4, 1)
    assert today_local(datetime(2026, 3, 31, 21, 59, tzinfo=UTC)) == date(2026, 3, 31)


def test_window_follows_alert_thresholds_setting(clerk, reviewer, company, db):
    d = upload(clerk, company["id"], type_id(db, "license"),
               expiry_date=(today_local() + timedelta(days=50)).isoformat())
    d = reviewer.post(f"/api/documents/{d['id']}/verify", json={"version": d["version"]}).json()
    assert d["status"] == "expiring_soon" and d["days_left"] == 50
    db.get(SystemSetting, "alerts.thresholds_days").value = [30, 15, 7]
    db.commit()
    assert clerk.get(f"/api/documents/{d['id']}").json()["status"] == "valid"


def test_sql_status_filter_matches_computed_status(clerk, reviewer, manager, db):
    t = today_local()
    no_expiry = manager.post("/api/document-types", json={"code": "articles", "name_ar": "عقد التأسيس",
                                                           "has_expiry": False}).json()["id"]
    cases = [("license", None, False, None), ("license", t - timedelta(days=1), True, None),
             ("license", t, True, None), ("license", t + timedelta(days=200), True, None),
             ("license", None, True, None), ("license", t + timedelta(days=10), "reject", None),
             ("license", t + timedelta(days=10), False, None), (no_expiry, None, True, None),
             ("commercial_register", None, None, "nofile")]
    for i, (code, expiry, action, mode) in enumerate(cases):
        co = clerk.post("/api/companies", json={"legal_name": f"شركة الحالة رقم {i} مختلفة {'ب' * i}"}).json()["company"]
        tid = code if len(code) > 30 else type_id(db, code)
        d = upload(clerk, co["id"], tid, content=None if mode == "nofile" else PDF,
                   **({"expiry_date": expiry.isoformat()} if expiry else {}))
        if action is True:
            reviewer.post(f"/api/documents/{d['id']}/verify", json={"version": d["version"]})
        elif action == "reject":
            reviewer.post(f"/api/documents/{d['id']}/reject", json={"version": d["version"], "reason": "غير مطابق"})
    all_docs = clerk.get("/api/documents", params={"page_size": 200}).json()["items"]
    assert len(all_docs) == len(cases)
    seen = set()
    for st in STATUSES:
        got = {x["id"] for x in clerk.get("/api/documents", params={"status": st, "page_size": 200}).json()["items"]}
        expected = {x["id"] for x in all_docs if x["status"] == st}
        assert got == expected, st
        seen |= {x["status"] for x in all_docs if x["status"] == st}
    assert seen == set(STATUSES)


@pytest.mark.parametrize("role", list(ROLES))
def test_document_permission_matrix(as_role, clerk, company, db, role):
    c = as_role(role)
    perms = set(ROLES[role]["permissions"])
    r = c.get(f"/api/companies/{company['id']}/documents")
    assert r.status_code == (200 if "documents.view" in perms else 403)
    r = c.post(f"/api/companies/{company['id']}/documents", data={"document_type_id": type_id(db, "license")})
    assert r.status_code == (201 if "documents.upload" in perms else 403)
    r = c.post("/api/document-types", json={"code": f"t_{role}", "name_ar": f"نوع {role}"})
    assert r.status_code == (201 if "document_types.manage" in perms else 403)
