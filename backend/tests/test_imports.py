"""المرحلة 8: استيراد الجرد بالمعاينة ثم التنفيذ، وقواعد التفريغ (وثيقة التحليل §1.3، تقرير الجرد §8)."""
import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.conftest import PG_URL
from app.models import (AuditLog, Category, Company, CompanyDocument, DuplicateCandidate, ImportBatch, ImportRow,
                        RegistrationRequest)

DATA = Path(__file__).resolve().parents[2] / "data" / "inventory"
STAGING = (DATA / "inventory_staging.json").read_bytes()
REVIEW_HEADER = ("المعرف,صفحة PDF,رقم البند,عنوان الورقة,الاسم كما ورد,الهواتف كما وردت,ملاحظة/نشاط كما ورد,"
                 "نوع القائمة,مشطوب,أسباب المراجعة,الاسم بعد المطابقة,الهاتف بعد المطابقة,التصنيف المعتمد,"
                 "قرار التكرار,المراجع,التاريخ")
REASON = "قرار مدير الإدارة رقم 7/2026 بتاريخ 2026-12-20"


def rec(row_id="T-1", **kw):
    base = {"row_id": row_id, "name_as_source": "شركة الاختبار", "sheet_heading_as_source": "تأمين",
            "suggested_category": "تأمين", "phones": ["0912345678"], "historical_note": "تجديد جميع المستندات",
            "list_type": "registered_inventory", "struck_in_source": False, "source_document": "جرد_اختبار.pdf",
            "source_page": 3, "source_item_no": "7", "transcription_line": 12, "flags": [],
            "review_reasons": ["لم يُطابَق بعد مع الأصل الورقي بواسطة موظف"]}
    base.update(kw)
    return base


def files(records=None, review=None, data=None):
    f = {"staging": ("inventory_staging.json", data if data is not None else
                     (STAGING if records is None else json.dumps(records, ensure_ascii=False).encode()),
                     "application/json")}
    if review is not None:
        f["review_sheet"] = ("review.csv", ("\ufeff" + review).encode(), "text/csv")
    return f


def post(client, path, records=None, options=None, review=None, data=None, **form):
    payload = {"options": json.dumps(options or {}, ensure_ascii=False), **form}
    return client.post(f"/api/imports{path}", files=files(records, review, data), data=payload)


@pytest.fixture
def clerk(as_role):
    return as_role("registration_clerk")


def cat_id(db, name):
    return str(db.scalar(select(Category.id).where(Category.name_ar == name)))


def companies(db):
    return db.scalar(select(func.count(Company.id)))


# ---------- الملف الحقيقي ----------

def test_preview_of_real_inventory_writes_nothing(clerk, db):
    r = post(clerk, "/preview")
    assert r.status_code == 200, r.text
    body = r.json()
    # تقرير الجرد: 377 سطراً، 4 مشطوبة، 304 نشطة في جرد المسجلين، و69 نشطة في قائمة غير المسجلين
    assert body["counts"] == {"imported": 304, "skipped_struck": 4, "skipped_unregistered": 69,
                              "skipped_already_imported": 0, "error": 0, "total": 377}
    assert companies(db) == 0
    assert db.scalar(select(func.count(ImportBatch.id))) == 0
    headings = {h["heading"]: h for h in body["headings"]}
    assert headings["مقاولات"]["count"] == 84
    assert headings["تأمين"]["suggested_category_id"] == cat_id(db, "تأمين")
    assert headings["غير معنونة (③/②)"]["suggested_category"] is None  # ص4: لا تصنيف مقترح
    struck = [x for x in body["rows"] if x["outcome"] == "skipped_struck"]
    assert {x["key"] for x in struck} == {"INV-043", "INV-149", "INV-326", "INV-327"}


def test_import_real_inventory_follows_transcription_rules(clerk, db, users):
    r = post(clerk, "", note="الدفعة الأولى")
    assert r.status_code == 201, r.text
    counts = r.json()["counts"]
    assert counts["imported"] == 304 and counts["with_category"] == 0
    assert companies(db) == 304

    by_ref = {c.source_ref.split(" ")[0]: c for c in db.scalars(select(Company))}
    c = by_ref["INV-003"]
    assert c.name_as_source == "القافلة" and c.legal_name == "القافلة"
    assert [p.number_raw for p in c.phones] == ["0214626930"]  # الصفر الأول باقٍ
    assert c.historical_note == "تجديد جميع المستندات"
    assert c.source_document == "قائمة_جرد_الشركات_اليدوية.pdf" and c.source_page == 1
    assert c.source_ref.startswith("INV-003 · بند 3")
    assert c.record_status == "pending_review" and c.needs_human_review is True
    assert "لم يُطابَق بعد مع الأصل الورقي بواسطة موظف" in c.review_reasons
    assert any(x.startswith("التصنيف لم يُعتمد بعد") for x in c.review_reasons)
    assert c.categories == [] and c.created_by == users["registration_clerk"].id

    # رقم فيه خانة غير مقروءة: لا يُحفظ رقماً ولا يُخمَّن، بل يبقى كما ورد في أسباب المراجعة
    c = by_ref["INV-025"]
    assert c.phones == []
    assert any("091?593838" in x for x in c.review_reasons)

    # الملاحظات التاريخية لا تولّد مستندات ولا طلبات
    assert db.scalar(select(func.count(CompanyDocument.id))) == 0
    assert db.scalar(select(func.count(RegistrationRequest.id))) == 0
    # التكرار يُسجَّل اشتباهاً ولا يُدمج شيء
    dups = db.scalar(select(func.count(DuplicateCandidate.id)))
    assert dups > 0 and counts["duplicate_candidates"] == dups and companies(db) == 304
    # صف لكل سطر، والمشطوب ومن قائمة غير المسجلين محفوظ بسببه دون شركة
    assert db.scalar(select(func.count(ImportRow.id))) == 377
    row = db.scalar(select(ImportRow).where(ImportRow.source_key == "INV-149"))
    assert row.outcome == "skipped_struck" and row.company_id is None
    assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "import.run")) == 1


def test_reimport_never_creates_a_second_record(clerk, db):
    assert post(clerk, "").status_code == 201
    r = post(clerk, "/preview")
    assert r.json()["counts"]["skipped_already_imported"] == 304
    assert r.json()["counts"]["imported"] == 0
    r = post(clerk, "")
    assert r.status_code == 409
    assert companies(db) == 304


# ---------- القرارات الإدارية ----------

def test_category_mapping_needs_documented_reason(clerk, db):
    opts = {"category_mapping": {"تأمين": cat_id(db, "تأمين")}}
    r = post(clerk, "/preview", options=opts)
    assert r.status_code == 422 and "قرار إداري" in r.json()["detail"]
    r = post(clerk, "", options={**opts, "mapping_reason": REASON})
    assert r.status_code == 201, r.text
    assert r.json()["counts"]["with_category"] == 26
    assert r.json()["options"]["mapping_reason"] == REASON
    insured = db.scalars(select(Company).where(Company.primary_category_id == uuid.UUID(cat_id(db, "تأمين")))).all()
    assert len(insured) == 26
    assert all(not any(x.startswith("التصنيف لم يُعتمد") for x in c.review_reasons) for c in insured)


def test_mapping_to_inactive_category_is_refused(clerk, db):
    cat = db.scalar(select(Category).where(Category.name_ar == "تأمين"))
    cat.is_active = False
    db.commit()
    r = post(clerk, "/preview", options={"category_mapping": {"تأمين": str(cat.id)}, "mapping_reason": REASON})
    assert r.status_code == 422 and "معطّل" in r.json()["detail"]


def test_unregistered_list_only_with_documented_decision(clerk, db):
    r = post(clerk, "/preview", options={"include_unregistered": True})
    assert r.status_code == 422
    r = post(clerk, "", options={"include_unregistered": True, "unregistered_reason": REASON})
    assert r.status_code == 201, r.text
    assert r.json()["counts"]["imported"] == 373
    c = db.scalar(select(Company).where(Company.source_ref.like("INV-307 %")))
    assert c.activity == "خدمات نفطية"  # النشاط كما ورد، لا تصنيف
    assert any("غير مسجلة لدينا" in x for x in c.review_reasons)
    assert c.categories == []


# ---------- ورقة المطابقة البشرية ----------

def test_review_sheet_applies_human_matching_without_merging(clerk, db):
    review = REVIEW_HEADER + "\n" + ",".join([
        "T-1", "3", "7", "تأمين", "شركة الاختبار", "0912345678", "", "جرد المسجلين", "", "",
        "شركة الاختبار للتأمين", "0912345679، 0213333333", "تأمين", "تكرار مع T-9", "أحمد", "2026-12-21"]) + "\n"
    r = post(clerk, "", records=[rec()], review=review)
    assert r.status_code == 201, r.text
    c = db.scalar(select(Company))
    assert c.name_as_source == "شركة الاختبار"  # الأصل لا يتغير
    assert c.legal_name == "شركة الاختبار للتأمين"
    assert [p.number_raw for p in c.phones] == ["0912345679", "0213333333"]
    assert [x.name_ar for x in c.categories] == ["تأمين"]
    assert "لم يُطابَق بعد مع الأصل الورقي بواسطة موظف" not in c.review_reasons
    assert any("أحمد" in x for x in c.review_reasons)
    assert any("قرار التكرار في ورقة المراجعة (لم يُنفَّذ آلياً): تكرار مع T-9" == x for x in c.review_reasons)
    assert c.needs_human_review is True and c.record_status == "pending_review"
    row = db.scalar(select(ImportRow))
    assert row.review["reviewer"] == "أحمد"


def test_review_sheet_unknown_category_is_flagged_not_created(clerk, db):
    review = REVIEW_HEADER + "\nT-1" + "," * 11 + "خدمات فضائية,,,\n"
    r = post(clerk, "", records=[rec()], review=review)
    assert r.status_code == 201, r.text
    c = db.scalar(select(Company))
    assert c.categories == []
    assert any("خدمات فضائية" in x for x in c.review_reasons)
    assert db.scalar(select(func.count(Category.id)).where(Category.name_ar == "خدمات فضائية")) == 0


def test_review_sheet_must_be_the_review_csv(clerk):
    r = post(clerk, "/preview", records=[rec()], review="a,b\n1,2\n")
    assert r.status_code == 422 and "المعرف" in r.json()["detail"]


# ---------- حالات السطر ----------

def test_row_rules(clerk, db):
    records = [
        rec("A", name_as_source="  مؤسسة «النور»  "),
        rec("B", name_as_source=""),                               # سطر بلا اسم: لا سجل
        rec("C", struck_in_source=True),
        rec("D", list_type="غريب"),
        rec("E", phones=["09", "091?220303", "00216 7410 1100"]),   # ناقص يُحفظ كما ورد، وغير المقروء لا
        rec("A"),                                                   # معرف مكرر في الملف
        {"row_id": "F"},                                            # سجل ناقص الحقول
        "نص",
    ]
    r = post(clerk, "/preview", records=records)
    assert r.status_code == 200, r.text
    rows = {x["position"]: x for x in r.json()["rows"]}
    assert [rows[i]["outcome"] for i in range(1, 9)] == [
        "imported", "error", "skipped_struck", "error", "imported", "error", "error", "error"]
    assert rows[1]["legal_name"] == "مؤسسة «النور»"
    assert rows[5]["phones"] == ["09", "00216 7410 1100"]
    assert "سطر بلا اسم" in rows[2]["message"]
    r = post(clerk, "", records=records)
    assert r.status_code == 201
    assert companies(db) == 2
    assert db.scalar(select(func.count(ImportRow.id))) == 8


def test_empty_file_creates_nothing(clerk, db):
    r = post(clerk, "", records=[])
    assert r.status_code == 409
    assert companies(db) == 0 and db.scalar(select(func.count(ImportBatch.id))) == 0


@pytest.mark.parametrize("data,msg", [(b"{not json", "JSON"), (b'{"a": 1}', "قائمة"), (b"\xff\xfe", "UTF-8")])
def test_invalid_files(clerk, data, msg):
    r = post(clerk, "/preview", data=data)
    assert r.status_code == 422 and msg in r.json()["detail"]


def test_file_changed_since_preview(clerk, db):
    r = post(clerk, "", records=[rec()], expected_sha256="0" * 64)
    assert r.status_code == 409 and "المعاينة" in r.json()["detail"]
    assert companies(db) == 0


def test_imported_names_are_found_by_arabic_search(clerk, db):
    post(clerk, "", records=[rec(name_as_source="الأثير العربي")])
    r = clerk.get("/api/companies", params={"q": "الاثير"})
    assert r.json()["total"] == 1


def test_duplicates_within_the_batch_and_against_existing(clerk, db):
    assert clerk.post("/api/companies", json={"legal_name": "شركة الواحة", "phones": ["0911111111"]}).status_code == 201
    r = post(clerk, "", records=[rec("A", name_as_source="شركة الواحه", phones=[]),
                                 rec("B", name_as_source="مؤسسة البحر", phones=["0922222222"]),
                                 rec("C", name_as_source="مؤسسة الجبل", phones=["0922222222"])])
    assert r.status_code == 201
    reasons = sorted(d.reason for d in db.scalars(select(DuplicateCandidate)))
    assert reasons == ["same_name", "same_phone"]
    assert companies(db) == 4


# ---------- الصلاحيات والمراجعة ----------

def test_permissions(as_role):
    for role in ("document_reviewer", "approver", "auditor", "department_manager"):
        assert post(as_role(role), "/preview", records=[rec()]).status_code == 403
    assert as_role("approver").get("/api/imports").status_code == 403
    assert as_role("auditor").get("/api/imports").status_code == 200
    assert as_role("document_reviewer").get("/api/imports").status_code == 200


def test_review_queue_and_verification_by_another_person(clerk, as_role, db):
    r = post(clerk, "", records=[rec("A"), rec("B", name_as_source="مؤسسة أخرى", phones=[])])
    batch = r.json()["id"]
    reviewer = as_role("document_reviewer")
    q = reviewer.get(f"/api/imports/{batch}/rows", params={"queue": True}).json()
    assert q["total"] == 2
    item = q["items"][0]
    assert item["company"]["record_status"] == "pending_review" and item["company"]["needs_human_review"] is True
    cid = item["company_id"]
    company = clerk.get(f"/api/companies/{cid}").json()
    # من استورد لا يعتمد ما استورده
    assert clerk.post(f"/api/companies/{cid}/verify", json={"version": company["version"]}).status_code == 403
    r = reviewer.post(f"/api/companies/{cid}/verify", json={"version": company["version"], "note": "طوبق مع الأصل"})
    assert r.status_code == 200, r.text
    q = reviewer.get(f"/api/imports/{batch}/rows", params={"queue": True}).json()
    assert q["total"] == 1
    rows = reviewer.get(f"/api/imports/{batch}/rows", params={"outcome": "imported", "q": "أخرى"}).json()
    assert rows["total"] == 1


def test_import_trail_is_append_only(clerk, db):
    post(clerk, "", records=[rec()])
    for stmt in ("UPDATE import_rows SET outcome = 'error'", "DELETE FROM import_rows",
                 "UPDATE import_batches SET note = 'x'", "DELETE FROM import_batches"):
        with pytest.raises((IntegrityError, DBAPIError)):
            db.execute(text(stmt))
        db.rollback()


@pytest.mark.skipif(not PG_URL, reason="يتطلب PostgreSQL (TEST_DATABASE_URL)")
def test_concurrent_imports_of_same_file_never_duplicate(app, users, db):
    from fastapi.testclient import TestClient

    from tests.conftest import login
    from tests.test_concurrency import _run_parallel
    records = [rec(f"P-{i}", name_as_source=f"شركة رقم {i}", phones=[]) for i in range(40)]
    clients = []
    for _ in range(4):
        c = TestClient(app)
        login(c, "registration-clerk")
        clients.append(c)
    codes = []
    assert _run_parallel(4, lambda i: codes.append(post(clients[i], "", records=records).status_code)) == []
    assert sorted(codes) == [201, 409, 409, 409]
    db.expire_all()
    assert companies(db) == 40
    assert db.scalar(select(func.count(ImportRow.id)).where(ImportRow.outcome == "imported")) == 40
    for c in clients:
        c.close()
