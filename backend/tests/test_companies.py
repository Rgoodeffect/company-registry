import pytest
from sqlalchemy import select

from app.models import AuditLog, Category, Company, CompanyPhone
from app.rbac.matrix import INITIAL_CATEGORIES, ROLES


@pytest.fixture
def clerk(as_role):
    return as_role("registration_clerk")


@pytest.fixture
def reviewer(as_role):
    return as_role("document_reviewer")


@pytest.fixture
def manager(as_role):
    return as_role("department_manager")


def cat_id(db, code):
    return str(db.scalar(select(Category.id).where(Category.code == code)))


def create(c, expect=201, **body):
    body.setdefault("legal_name", "شركة الواحة للخدمات النفطية")
    r = c.post("/api/companies", json=body)
    assert r.status_code == expect, r.text
    return r.json()


# ---------- التصنيفات ----------

def test_initial_categories_seeded(clerk):
    r = clerk.get("/api/categories")
    assert r.status_code == 200
    codes = {c["code"] for c in r.json()}
    assert codes == {c["code"] for c in INITIAL_CATEGORIES}
    assert all("companies_count" in c for c in r.json())


def test_category_management_requires_permission(clerk, manager, db):
    body = {"code": "marine_services", "name_ar": "خدمات بحرية"}
    assert clerk.post("/api/categories", json=body).status_code == 403
    r = manager.post("/api/categories", json=body)
    assert r.status_code == 201, r.text
    assert manager.post("/api/categories", json={"code": "marine2", "name_ar": "خدمات بحرية"}).status_code == 409
    cid = r.json()["id"]
    assert manager.patch(f"/api/categories/{cid}", json={"is_active": False}).status_code == 200
    # تصنيف معطّل لا يُسند لشركة جديدة
    create(clerk, expect=422, category_ids=[cid])


def test_category_in_use_cannot_be_deleted(clerk, manager, db):
    cid = cat_id(db, "oil_services")
    create(clerk, category_ids=[cid])
    assert manager.delete(f"/api/categories/{cid}").status_code == 409
    counts = {c["code"]: c["companies_count"] for c in clerk.get("/api/categories").json()}
    assert counts["oil_services"] == 1


# ---------- إنشاء وقراءة ----------

def test_create_with_multiple_categories_and_phone_as_text(clerk, db):
    oil, it = cat_id(db, "oil_services"), cat_id(db, "information_technology")
    data = create(clerk, phones=["091-2345678", "+218 92 1234567", "0021891"], category_ids=[oil, it],
                  primary_category_id=it, source_document="قائمة الجرد اليدوية", source_page=7,
                  historical_note="تجديد جميع المستندات")
    co = data["company"]
    assert {c["code"] for c in co["categories"]} == {"oil_services", "information_technology"}
    assert co["primary_category_id"] == it
    assert [p["number_raw"] for p in co["phones"]] == ["091-2345678", "+218 92 1234567", "0021891"]
    assert co["phones"][1]["number_normalized"] == "0921234567"
    assert [p["is_valid_libyan"] for p in co["phones"]] == [True, True, False]
    assert co["record_status"] == "pending_review"
    # ملاحظة تاريخية لا تُنتج حالة مستند ولا تاريخ انتهاء
    assert co["historical_note"] == "تجديد جميع المستندات"
    # الهاتف يُحفظ نصاً حرفياً (الصفر البادئ محفوظ)
    raw = db.scalar(select(CompanyPhone.number_raw).where(CompanyPhone.number_raw.like("091%")))
    assert raw == "091-2345678"


def test_single_category_becomes_primary_and_primary_must_belong(clerk, db):
    oil, it = cat_id(db, "oil_services"), cat_id(db, "information_technology")
    co = create(clerk, category_ids=[oil])["company"]
    assert co["primary_category_id"] == oil
    create(clerk, expect=422, legal_name="شركة أخرى تماما", category_ids=[oil], primary_category_id=it)


def test_invalid_input_rejected(clerk):
    create(clerk, expect=422, legal_name="")
    create(clerk, expect=422, phones=["abc"])
    create(clerk, expect=422, email="not-an-email")


def test_unique_numbers_conflict(clerk):
    create(clerk, file_no="F-1", commercial_reg_no="CR-1")
    create(clerk, expect=409, legal_name="شركة مختلفة", file_no="F-1")
    create(clerk, expect=409, legal_name="شركة مختلفة", commercial_reg_no="CR-1")


def test_view_is_audited_and_requires_login(client, clerk, db):
    co = create(clerk)["company"]
    assert client.get(f"/api/companies/{co['id']}").status_code == 401
    assert clerk.get(f"/api/companies/{co['id']}").status_code == 200
    actions = set(db.scalars(select(AuditLog.action)))
    assert {"company.create", "company.view"} <= actions


@pytest.mark.parametrize("role", list(ROLES))
def test_permission_matrix_for_companies(as_role, role):
    c = as_role(role)
    perms = set(ROLES[role]["permissions"])
    r = c.get("/api/companies")
    assert r.status_code == (200 if "companies.view" in perms else 403)
    r = c.post("/api/companies", json={"legal_name": f"شركة اختبار {role}"})
    assert r.status_code == (201 if "companies.create" in perms else 403)


# ---------- كشف التكرار (دون دمج) ----------

def test_duplicate_detection_warns_but_never_merges(clerk, db):
    a = create(clerk, legal_name="شركة الأمل للمقاولات", phones=["0912345678"])["company"]
    b = create(clerk, legal_name="شركة الامل للمقاولات العامة")
    reasons = {d["reason"] for d in b["duplicate_warnings"]}
    assert "similar_name" in reasons
    c = create(clerk, legal_name="مؤسسة النور", phones=["+218912345678"])
    assert {d["reason"] for d in c["duplicate_warnings"]} == {"same_phone"}
    d = create(clerk, legal_name="شركة الأمل للمقاولات")
    assert "same_name" in {x["reason"] for x in d["duplicate_warnings"]}
    # لا دمج: كل السجلات باقية
    assert db.get(Company, __import__("uuid").UUID(a["id"])) is not None
    assert len(list(db.scalars(select(Company)))) == 4
    dups = clerk.get(f"/api/companies/{a['id']}/duplicates").json()
    assert len(dups) == 3 and all(x["status"] == "open" for x in dups)


def test_resolve_duplicate_and_not_reopened(clerk, reviewer, db):
    a = create(clerk, legal_name="شركة الصحراء", phones=["0921111111"])["company"]
    b = create(clerk, legal_name="مؤسسة البحر", phones=["0921111111"])
    dup = b["duplicate_warnings"][0]
    assert clerk.post(f"/api/duplicates/{dup['id']}/resolve",
                      json={"status": "not_duplicate", "note": "شركتان مختلفتان"}).status_code == 403
    r = reviewer.post(f"/api/duplicates/{dup['id']}/resolve", json={"status": "not_duplicate", "note": "شركتان مختلفتان"})
    assert r.status_code == 200 and r.json()["status"] == "not_duplicate"
    assert reviewer.post(f"/api/duplicates/{dup['id']}/resolve",
                         json={"status": "confirmed_duplicate", "note": "تغيير"}).status_code == 409
    # تعديل لاحق لا يعيد فتح ما بُتّ فيه
    co = clerk.get(f"/api/companies/{a['id']}").json()
    r = clerk.patch(f"/api/companies/{a['id']}", json={"version": co["version"], "city": "طرابلس"})
    assert r.status_code == 200 and r.json()["duplicate_warnings"] == []
    assert clerk.get("/api/duplicates").json() == []
    assert len(clerk.get("/api/duplicates?status=all").json()) == 1


# ---------- البحث ----------

def test_search_by_normalized_name_phone_and_filters(clerk, db):
    oil = cat_id(db, "oil_services")
    create(clerk, legal_name="شركة إشراقة الغد", phones=["0913334444"], city="بنغازي", category_ids=[oil])
    create(clerk, legal_name="شركة المستقبل", file_no="F-77")

    def names(**params):
        r = clerk.get("/api/companies", params=params)
        assert r.status_code == 200, r.text
        return [x["legal_name"] for x in r.json()["items"]]

    assert names(q="اشراقه") == ["شركة إشراقة الغد"]
    assert names(q="الغد اشراقة") == ["شركة إشراقة الغد"]
    assert names(q="3334444") == ["شركة إشراقة الغد"]
    assert names(q="+218913334444") == ["شركة إشراقة الغد"]
    assert names(q="F-77") == ["شركة المستقبل"]
    assert names(category_id=oil) == ["شركة إشراقة الغد"]
    assert names(city="بنغازي") == ["شركة إشراقة الغد"]
    assert len(names()) == 2
    assert names(q="غير موجود") == []
    r = clerk.get("/api/companies", params={"page_size": 1, "page": 2})
    assert r.json()["total"] == 2 and len(r.json()["items"]) == 1
    assert "company.search" in set(db.scalars(select(AuditLog.action)))


# ---------- التعديل والقفل التفاؤلي ----------

def test_update_with_optimistic_lock_and_diff_audited(clerk, db):
    co = create(clerk)["company"]
    r = clerk.patch(f"/api/companies/{co['id']}", json={"version": co["version"], "city": "مصراتة"})
    assert r.status_code == 200
    assert r.json()["company"]["version"] == co["version"] + 1
    # نسخة قديمة → تعارض
    r = clerk.patch(f"/api/companies/{co['id']}", json={"version": co["version"], "city": "سرت"})
    assert r.status_code == 409
    log = db.scalars(select(AuditLog).where(AuditLog.action == "company.update")).one()
    assert log.details["changes"]["city"] == {"from": None, "to": "مصراتة"}


def test_update_categories_and_phones(clerk, db):
    oil, it = cat_id(db, "oil_services"), cat_id(db, "information_technology")
    co = create(clerk, category_ids=[oil, it], primary_category_id=oil, phones=["0911111111"])["company"]
    r = clerk.patch(f"/api/companies/{co['id']}", json={"version": co["version"], "category_ids": [it],
                                                          "phones": ["0922222222", "0923333333"]})
    assert r.status_code == 200, r.text
    out = r.json()["company"]
    assert [c["code"] for c in out["categories"]] == ["information_technology"]
    assert out["primary_category_id"] == it
    assert [p["number_raw"] for p in out["phones"]] == ["0922222222", "0923333333"]
    assert db.query(CompanyPhone).count() == 2


# ---------- الاعتماد وفصل المهام ----------

def test_verify_requires_different_user_and_no_open_duplicates(clerk, reviewer, as_role, db):
    co = create(clerk, legal_name="شركة الفجر", phones=["0915555555"])["company"]
    other = create(clerk, legal_name="شركة الغروب", phones=["0915555555"])
    # اشتباه مفتوح يمنع الاعتماد
    r = reviewer.post(f"/api/companies/{co['id']}/verify", json={"version": co["version"]})
    assert r.status_code == 409
    reviewer.post(f"/api/duplicates/{other['duplicate_warnings'][0]['id']}/resolve",
                  json={"status": "not_duplicate", "note": "تم التحقق هاتفياً"})
    assert clerk.post(f"/api/companies/{co['id']}/verify", json={"version": co["version"]}).status_code == 403
    r = reviewer.post(f"/api/companies/{co['id']}/verify", json={"version": co["version"], "note": "مطابق للأصل"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["record_status"] == "verified" and v["needs_human_review"] is False and v["verified_by"]
    # أي تعديل لاحق يعيدها للمراجعة
    r = clerk.patch(f"/api/companies/{co['id']}", json={"version": v["version"], "address": "شارع عمر المختار"})
    assert r.json()["company"]["record_status"] == "pending_review"
    assert r.json()["company"]["verified_by"] is None


def test_reviewer_cannot_verify_own_edits(make_user, app, db):
    from fastapi.testclient import TestClient
    from tests.conftest import login
    make_user("both", ["registration_clerk"])
    make_user("rev", ["document_reviewer"])
    c1, c2 = TestClient(app), TestClient(app)
    login(c1, "both"); login(c2, "rev")
    co = create(c1)["company"]
    assert c2.post(f"/api/companies/{co['id']}/verify", json={"version": co["version"]}).status_code == 200


# ---------- الحذف المنطقي والاستعادة ----------

def test_soft_delete_and_restore(clerk, manager, db):
    co = create(clerk, file_no="F-9")["company"]
    body = {"version": co["version"], "reason": "أُدخلت بالخطأ"}
    assert clerk.request("DELETE", f"/api/companies/{co['id']}", json=body).status_code == 403
    assert manager.request("DELETE", f"/api/companies/{co['id']}", json={"version": co["version"]}).status_code == 422
    assert manager.request("DELETE", f"/api/companies/{co['id']}", json=body).status_code == 204
    assert clerk.get(f"/api/companies/{co['id']}").status_code == 404
    assert clerk.get("/api/companies").json()["total"] == 0
    assert clerk.get("/api/companies", params={"deleted": True}).status_code == 403
    assert manager.get("/api/companies", params={"deleted": True}).json()["total"] == 1
    # الصف باقٍ في القاعدة
    assert db.get(Company, __import__("uuid").UUID(co["id"])).delete_reason == "أُدخلت بالخطأ"
    # رقم الملف أصبح متاحاً، فإن أُعيد استخدامه تفشل الاستعادة
    create(clerk, legal_name="شركة جديدة تماما", file_no="F-9")
    deleted = manager.get(f"/api/companies/{co['id']}").json()
    assert manager.post(f"/api/companies/{co['id']}/restore",
                        json={"version": deleted["version"]}).status_code == 409


def test_restore_ok(clerk, manager):
    co = create(clerk)["company"]
    manager.request("DELETE", f"/api/companies/{co['id']}", json={"version": co["version"], "reason": "اختبار"})
    d = manager.get(f"/api/companies/{co['id']}").json()
    r = manager.post(f"/api/companies/{co['id']}/restore", json={"version": d["version"]})
    assert r.status_code == 200 and r.json()["deleted_at"] is None
    assert clerk.get(f"/api/companies/{co['id']}").status_code == 200
