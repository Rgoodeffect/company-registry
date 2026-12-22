"""المرحلة 6: لوحة التحكم وصحة أعدادها، والبحث السريع الموحد، وتصدير CSV وExcel وPDF."""
import io
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader
from sqlalchemy import select

from app.core.time import today_local
from app.models import AuditLog, Category
from app.services import documents as docsvc
from tests.test_alerts import verified_doc
from tests.test_certificates import approved_request, configure, issue
from tests.test_documents import PDF, type_id

T = today_local()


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
def auditor(as_role):
    return as_role("auditor")


def company(clerk, name, **extra):
    r = clerk.post("/api/companies", json={"legal_name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()["company"]


def section(d, key, status):
    return next(x["count"] for x in d[key]["by_status"] if x["status"] == status)


# ---------- لوحة التحكم ----------

def test_dashboard_counts_match_lists(users, as_role, clerk, reviewer, manager, db):
    approver, issuer = as_role("approver"), as_role("certificate_issuer")
    configure(manager)
    # شهادة سارية (ومعها شركة معتمدة بمستند ساري بعد 365 يوماً)
    cert = issue(issuer, approved_request(db, clerk, reviewer, approver, manager, name="شركة لوحة التحكم"))
    # مستندات بحالات مختلفة
    verified_doc(clerk, reviewer, db, T + timedelta(days=5), name="شركة المستند القريب")       # ينتهي قريباً (0–7)
    verified_doc(clerk, reviewer, db, T + timedelta(days=40), name="مؤسسة المستند المتوسط")     # ينتهي قريباً (31–60)
    pend = company(clerk, "منشأة المستند المعلق")
    clerk.post(f"/api/companies/{pend['id']}/documents",
               data={"document_type_id": type_id(db, "license")}, files={"file": ("f.pdf", PDF, "application/pdf")})
    deleted = company(clerk, "سجل محذوف للاختبار")
    r = manager.request("DELETE", f"/api/companies/{deleted['id']}",
                        json={"version": deleted["version"], "reason": "أُدخل بالخطأ أثناء الاختبار"})
    assert r.status_code == 204
    company(clerk, "شركة بلا تصنيف ولا مستندات")

    d = manager.get("/api/dashboard").json()
    assert d["today"] == T.isoformat()
    # الشركات: المحذوفة لا تُعد
    listed = manager.get("/api/companies", params={"page_size": 200}).json()["total"]
    assert d["companies"]["total"] == listed == 5
    assert section(d, "companies", "verified") == 1 and section(d, "companies", "pending_review") == 4
    assert d["companies"]["needs_human_review"] == manager.get("/api/companies",
                                                               params={"needs_review": True}).json()["total"]
    oil = next(x for x in d["companies"]["by_category"] if x["name"] == "خدمات نفطية")
    assert oil["count"] == 1 and d["companies"]["without_category"] == 4
    # المستندات: كل حالة = عدد القائمة المفلترة بالحالة نفسها
    for st in docsvc.STATUSES:
        n = manager.get("/api/documents", params={"status": st}).json()["total"]
        assert section(d, "documents", st) == n, st
    assert section(d, "documents", "expiring_soon") == 2 and section(d, "documents", "pending_review") == 1
    assert section(d, "documents", "valid") == 1
    assert d["documents"]["total"] == sum(x["count"] for x in d["documents"]["by_status"]) == 4
    buckets = {b["label"]: b["count"] for b in d["documents"]["expiry_buckets"]}
    assert buckets == {"منتهٍ": 0, "0–7 يوماً": 1, "8–15 يوماً": 0, "16–30 يوماً": 0, "31–60 يوماً": 1,
                       "61–90 يوماً": 0}
    # الطلبات والشهادات
    assert d["requests"]["total"] == 1 and section(d, "requests", "certificate_issued") == 1
    assert d["requests"]["active"] == 0
    assert section(d, "certificates", "valid") == 1 and d["certificates"]["issued_this_year"] == 1
    assert d["certificates"]["total"] == 1
    assert cert["serial_no"]
    assert d["alerts_last_run"] is None
    manager.post("/api/alerts/run")
    assert manager.get("/api/dashboard").json()["alerts_last_run"]["status"] == "succeeded"


def test_dashboard_requires_reports_view_and_sections_follow_permissions(users, as_role, auditor):
    for role in ("registration_clerk", "approver", "certificate_issuer", "system_admin", "document_reviewer"):
        assert as_role(role).get("/api/dashboard").status_code == 403, role
    d = auditor.get("/api/dashboard").json()
    assert {"companies", "documents", "requests", "certificates"} <= set(d)


# ---------- البحث السريع ----------

def test_quick_search_unified_normalized_and_permission_filtered(users, as_role, clerk, reviewer, manager, db):
    approver, issuer = as_role("approver"), as_role("certificate_issuer")
    configure(manager)
    req = approved_request(db, clerk, reviewer, approver, manager, name="مؤسسة الأمل للخدمات النفطية")
    cert = issue(issuer, req)
    verified_doc(clerk, reviewer, db, T + timedelta(days=100), name="شركة أخرى")  # doc_no = 77/2026
    # تطبيع: «الامل» تطابق «الأمل»
    r = manager.get("/api/search", params={"q": "الامل"})
    assert r.status_code == 200
    res = r.json()["results"]
    assert res["companies"]["total"] == 1 and res["companies"]["items"][0]["title"] == "مؤسسة الأمل للخدمات النفطية"
    assert res["requests"]["total"] == 1 and res["certificates"]["total"] == 1
    assert res["certificates"]["items"][0]["status_ar"] == "سارية"
    # برقم الطلب، وبجزء من رقم الشهادة، وبرقم المستند
    assert manager.get("/api/search", params={"q": req["request_no"]}).json()["results"]["requests"]["total"] == 1
    part = cert["serial_no"][-6:]
    assert manager.get("/api/search", params={"q": part}).json()["results"]["certificates"]["total"] == 1
    assert manager.get("/api/search", params={"q": "77/2026"}).json()["results"]["documents"]["total"] == 1
    # الصلاحيات: موظف التسجيل لا يرى الشهادات، ومصدر الشهادات لا يرى المستندات
    assert "certificates" not in clerk.get("/api/search", params={"q": "الامل"}).json()["results"]
    assert "documents" not in issuer.get("/api/search", params={"q": "الامل"}).json()["results"]
    # أحرف LIKE الخاصة لا تطابق كل شيء
    assert manager.get("/api/search", params={"q": "%%"}).json()["results"]["certificates"]["total"] == 0
    assert manager.get("/api/search", params={"q": "ا"}).status_code == 422
    assert db.scalars(select(AuditLog).where(AuditLog.action == "search.quick")).first() is not None


# ---------- التصدير ----------

@pytest.fixture
def sample(clerk, db):
    oil = str(db.scalar(select(Category.id).where(Category.code == "oil_services")))
    company(clerk, "=HYPERLINK(\"http://evil\",\"x\")", city="طرابلس", phones=["+218 91 123 4567"])
    company(clerk, "شركة الواحة للمقاولات", city="بنغازي", category_ids=[oil], file_no="F-17")
    company(clerk, "مؤسسة النخيل", city="طرابلس")
    return oil


def test_csv_utf8_bom_arabic_and_formula_injection_guard(sample, manager, db):
    r = manager.get("/api/reports/companies", params={"format": "csv"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert r.content.startswith(b"\xef\xbb\xbf")
    assert "attachment" in r.headers["content-disposition"] and "filename*=UTF-8''" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    text_ = r.content.decode("utf-8-sig")
    lines = text_.split("\r\n")
    assert lines[0].startswith("رقم الملف,الاسم القانوني,")
    assert len([x for x in lines if x]) == 4
    assert "شركة الواحة للمقاولات" in text_ and "بنغازي" in text_
    assert "'=HYPERLINK" in text_ and ",=HYPERLINK" not in text_ and '"=HYPERLINK' not in text_
    assert "'+218 91 123 4567" in text_  # يبدأ بـ + فيُحمى، والرقم نفسه كما أُدخل
    e = db.scalars(select(AuditLog).where(AuditLog.action == "report.export")).one()
    assert e.details["format"] == "csv" and e.details["rows"] == 3 and e.actor_username == "department-manager"


def test_csv_filters_apply(sample, manager):
    r = manager.get("/api/reports/companies", params={"format": "csv", "city": "طرابلس"})
    assert len([x for x in r.content.decode("utf-8-sig").split("\r\n") if x]) == 3
    r = manager.get("/api/reports/companies", params={"format": "json", "category_id": sample})
    assert r.json()["total"] == 1 and r.json()["rows"][0]["primary_category"] == "خدمات نفطية"


def test_xlsx_rtl_typed_cells_and_info_sheet(sample, manager):
    r = manager.get("/api/reports/companies", params={"format": "xlsx", "category_id": sample})
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb["التقرير"]
    assert ws.sheet_view.rightToLeft is True and ws.freeze_panes == "A2"
    assert ws["A1"].value == "رقم الملف" and ws["B2"].value == "شركة الواحة للمقاولات" and ws["A2"].value == "F-17"
    info = {row[0].value: row[1].value for row in wb["معلومات التقرير"].iter_rows()}
    assert info["التقرير"] == "سجل الشركات" and info["عدد السجلات"] == 1
    assert info["فلتر: التصنيف"] == "خدمات نفطية"  # الاسم لا المعرّف
    assert "department-manager" in info["أعدّه"]
    # الصيغة تبقى نصاً لا تُنفَّذ
    r = manager.get("/api/reports/companies", params={"format": "xlsx", "city": "طرابلس"})
    ws = load_workbook(io.BytesIO(r.content))["التقرير"]
    names = [ws.cell(row=i, column=2) for i in range(2, ws.max_row + 1)]
    evil = next(c for c in names if c.value.startswith("=HYPERLINK"))
    assert evil.data_type == "s"
    phone = ws.cell(row=evil.row, column=12).value
    assert phone == "+218 91 123 4567"


def test_xlsx_dates_are_real_dates(users, clerk, reviewer, manager, db):
    verified_doc(clerk, reviewer, db, T + timedelta(days=30))
    r = manager.get("/api/reports/documents", params={"format": "xlsx", "status": "expiring_soon"})
    wb = load_workbook(io.BytesIO(r.content))
    info = {row[0].value: row[1].value for row in wb["معلومات التقرير"].iter_rows()}
    assert info["فلتر: الحالة"] == "ينتهي قريباً"  # القيمة بالعربية لا الرمز
    ws = wb["التقرير"]
    headers = [c.value for c in ws[1]]
    expiry = ws.cell(row=2, column=headers.index("تاريخ الانتهاء") + 1).value
    assert expiry.date() == T + timedelta(days=30)
    assert ws.cell(row=2, column=headers.index("الأيام المتبقية") + 1).value == 30
    assert ws.cell(row=2, column=headers.index("الحالة") + 1).value == "ينتهي قريباً"


def test_pdf_arabic_multi_page_with_repeated_header(clerk, manager):
    for i in range(70):
        company(clerk, f"شركة رقم {i:03d} للتجربة", city="مصراتة")
    r = manager.get("/api/reports/companies", params={"format": "pdf", "city": "مصراتة"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    pdf = PdfReader(io.BytesIO(r.content))
    assert len(pdf.pages) >= 2
    first, last = pdf.pages[0].extract_text(), pdf.pages[-1].extract_text()
    assert "سجل الشركات" in first and "مصراتة" in first
    for page_text in (first, last):  # رأس الجدول يتكرر في كل صفحة، والترقيم
        assert "الاسم القانوني" in page_text and "صفحة" in page_text
    assert r.headers["x-report-rows"] == "70"


def test_export_permissions(users, as_role, sample, auditor):
    # المدقق يعرض المعاينة ولا يصدّر
    assert auditor.get("/api/reports/companies").status_code == 200
    assert auditor.get("/api/reports/companies", params={"format": "csv"}).status_code == 403
    assert {r["name"] for r in auditor.get("/api/reports").json()} == {"companies", "documents", "requests",
                                                                     "certificates", "expiring"}
    assert all(not r["can_export"] for r in auditor.get("/api/reports").json())
    for role in ("registration_clerk", "certificate_issuer", "system_admin"):
        c = as_role(role)
        assert c.get("/api/reports").status_code == 403
        assert c.get("/api/reports/companies", params={"format": "csv"}).status_code == 403


def test_invalid_filters_rejected(manager):
    assert manager.get("/api/reports/nope").status_code == 404
    assert manager.get("/api/reports/companies", params={"format": "doc"}).status_code == 422
    assert manager.get("/api/reports/companies", params={"unknown": "1"}).status_code == 422
    assert manager.get("/api/reports/documents", params={"status": "bad"}).status_code == 422
    assert manager.get("/api/reports/certificates", params={"expiring_within_days": "-1"}).status_code == 422
    assert manager.get("/api/reports/companies", params={"city": ""}).status_code == 200  # الفارغ = بلا فلتر


def test_row_limit_refuses_and_audits(sample, manager, db, monkeypatch):
    from app.api.routes import reports as route
    monkeypatch.setattr(route, "get_settings", lambda: SimpleNamespace(export_max_rows=2, export_pdf_max_rows=1))
    r = manager.get("/api/reports/companies", params={"format": "pdf"})
    assert r.status_code == 422 and "CSV" in r.json()["detail"]
    assert manager.get("/api/reports/companies", params={"format": "xlsx"}).status_code == 422
    assert manager.get("/api/reports/companies", params={"format": "csv", "city": "طرابلس"}).status_code == 200
    outcomes = [e.outcome for e in db.scalars(select(AuditLog).where(AuditLog.action == "report.export")
                                              .order_by(AuditLog.id))]
    assert outcomes == ["failure", "failure", "success"]


def test_expiring_report_combines_documents_and_certificates(users, as_role, clerk, reviewer, manager, db):
    approver, issuer = as_role("approver"), as_role("certificate_issuer")
    configure(manager, months=1)
    cert = issue(issuer, approved_request(db, clerk, reviewer, approver, manager, name="شركة الشهادة القصيرة"))
    verified_doc(clerk, reviewer, db, T + timedelta(days=10), name="شركة المستند العاشر")
    verified_doc(clerk, reviewer, db, T + timedelta(days=200), name="شركة المستند البعيد")
    rows = manager.get("/api/reports/expiring").json()["rows"]
    assert [(r["kind"], r["days_left"]) for r in rows] == [("مستند", 10), ("شهادة", (date.fromisoformat(
        cert["expiry_date"]) - T).days)]
    assert rows[1]["item"] == cert["serial_no"]
    only_docs = manager.get("/api/reports/expiring", params={"kind": "documents", "within_days": 400}).json()
    assert only_docs["total"] == 3  # يشمل رخصة الشركة (365 يوماً) والمستند البعيد
    r = manager.get("/api/reports/expiring", params={"format": "pdf"})
    assert r.status_code == 200 and "ما ينتهي قريباً" in PdfReader(io.BytesIO(r.content)).pages[0].extract_text()


def test_requests_and_certificates_reports(users, as_role, clerk, reviewer, manager, db):
    approver, issuer = as_role("approver"), as_role("certificate_issuer")
    configure(manager)
    req = approved_request(db, clerk, reviewer, approver, manager, name="شركة تقرير الطلبات")
    cert = issue(issuer, req)
    rows = manager.get("/api/reports/requests").json()["rows"]
    assert rows[0]["request_no"] == req["request_no"] and rows[0]["status"] == "شهادة صادرة"
    assert manager.get("/api/reports/requests", params={"active_only": True}).json()["total"] == 0
    assert manager.get("/api/reports/requests", params={"created_from": T.isoformat()}).json()["total"] == 1
    assert manager.get("/api/reports/requests",
                       params={"created_to": (T - timedelta(days=1)).isoformat()}).json()["total"] == 0
    rows = manager.get("/api/reports/certificates", params={"status": "valid"}).json()["rows"]
    assert rows[0]["serial_no"] == cert["serial_no"] and rows[0]["status"] == "سارية"
    r = manager.get("/api/reports/certificates", params={"format": "csv"})
    assert cert["serial_no"] in r.content.decode("utf-8-sig")
