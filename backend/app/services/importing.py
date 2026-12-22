"""استيراد سجلات الجرد (وثيقة التحليل §1.3، تقرير الجرد §8).

القواعد:
- السطر المشطوب في الأصل لا يُنشئ شركة، ويبقى صفاً موثقاً بسببه.
- قائمة «شركات الغير مسجلة لدينا» لا تُستورد إلا بقرار إداري موثق (تقرير الجرد §8 بند 1).
- الاسم يُحفظ كما ورد في name_as_source دون تصحيح. الاسم القانوني هو الاسم كما ورد، إلا إن طابقه موظف
  في ورقة المراجعة فكتب «الاسم بعد المطابقة».
- الهاتف نص كما ورد. الرقم الذي فيه خانة غير مقروءة («?») لا يُحفظ رقماً، بل يُنقل كما هو إلى أسباب المراجعة.
- عنوان الورقة لا يصير تصنيفاً تلقائياً. الربط بالتصنيف يختاره المستخدم صراحة بسبب موثق، أو يأتي من عمود
  «التصنيف المعتمد» في ورقة المراجعة. غير ذلك تبقى الشركة بلا تصنيف، مع سبب مراجعة.
- الملاحظة التاريخية تُنقل إلى historical_note فقط، ولا تولّد مستنداً ولا تاريخاً ولا حالة.
- كل شركة مستوردة «بانتظار المراجعة» ومعلَّمة للمراجعة البشرية، وتُفحص للتكرار دون دمج.
- السطر الواحد لا يُستورد مرتين (قيد فريد في قاعدة البيانات).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.arabic import normalize_ar
from app.core.time import utcnow
from app.models import Category, Company, DuplicateCandidate, ImportBatch, ImportRow, User
from app.services import companies as companies_svc

LIST_REGISTERED = "registered_inventory"
LIST_UNREGISTERED = "unregistered"
LIST_TYPES = (LIST_REGISTERED, LIST_UNREGISTERED)
NOT_MATCHED_REASON = "لم يُطابَق بعد مع الأصل الورقي بواسطة موظف"
PHONE_OK = re.compile(r"[0-9٠-٩+\-.\s()/]+")
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20000
MIN_DECISION_REASON = 10

OUTCOME_LABELS_AR = {
    "imported": "أُنشئت شركة",
    "skipped_struck": "مشطوب في الأصل: لم يُستورد",
    "skipped_unregistered": "قائمة غير المسجلين: بانتظار قرار إداري",
    "skipped_already_imported": "مستورد في دفعة سابقة",
    "error": "خطأ في السطر",
}
LIST_TYPE_LABELS_AR = {LIST_REGISTERED: "جرد المسجلين", LIST_UNREGISTERED: "غير المسجلة لدينا"}


class ImportError_(Exception):
    """خطأ في الملف كله (لا في سطر منه)."""


class StagingRecord(BaseModel):
    """سطر من inventory_staging.json كما يولّده tools/inventory/analyze_transcription.py."""
    model_config = ConfigDict(extra="ignore")
    row_id: str = Field(min_length=1, max_length=50)
    name_as_source: str | None = Field(None, max_length=300)
    sheet_heading_as_source: str | None = Field(None, max_length=200)
    suggested_category: str | None = Field(None, max_length=200)
    activity_as_source: str | None = Field(None, max_length=300)
    phones: list[str] = Field(default_factory=list, max_length=20)
    historical_note: str | None = Field(None, max_length=2000)
    list_type: str = Field(max_length=40)
    struck_in_source: bool = False
    source_document: str = Field(min_length=1, max_length=300)
    source_page: int | None = Field(None, ge=1, le=100000)
    source_item_no: str | None = Field(None, max_length=20)
    transcription_line: int | None = None
    flags: list[str] = Field(default_factory=list)
    review_reasons: list[str] = Field(default_factory=list)


@dataclass
class ReviewEntry:
    """أعمدة المطابقة البشرية من inventory_review_sheet.csv (فارغة ما لم يملأها موظف)."""
    matched_name: str | None = None
    matched_phones: list[str] | None = None
    approved_category: str | None = None
    duplicate_decision: str | None = None
    reviewer: str | None = None
    reviewed_on: str | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v}


@dataclass
class Options:
    # عنوان الورقة كما ورد → معرّف التصنيف (اختيار صريح من المستخدم)
    category_mapping: dict[str, uuid.UUID] = field(default_factory=dict)
    mapping_reason: str | None = None
    include_unregistered: bool = False
    unregistered_reason: str | None = None
    note: str | None = None

    def validate(self) -> None:
        if self.category_mapping and len((self.mapping_reason or "").strip()) < MIN_DECISION_REASON:
            raise ImportError_("ربط عناوين الأوراق بالتصنيفات قرار إداري: اذكر سببه الموثق (10 أحرف على الأقل)")
        if self.include_unregistered and len((self.unregistered_reason or "").strip()) < MIN_DECISION_REASON:
            raise ImportError_("استيراد قائمة «غير المسجلة لدينا» قرار إداري: اذكر سببه الموثق (10 أحرف على الأقل)")

    def as_json(self) -> dict:
        return {"category_mapping": {k: str(v) for k, v in self.category_mapping.items()},
                "mapping_reason": self.mapping_reason, "include_unregistered": self.include_unregistered,
                "unregistered_reason": self.unregistered_reason}


@dataclass
class RowPlan:
    position: int
    rec: StagingRecord | None
    raw: dict
    outcome: str
    message: str | None = None
    company: dict | None = None  # حقول الشركة التي ستُنشأ
    category_id: uuid.UUID | None = None
    review: ReviewEntry | None = None

    @property
    def key(self) -> str:
        return self.rec.row_id if self.rec else f"#{self.position}"


# ---------- قراءة الملفات ----------

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_staging(data: bytes) -> list[tuple[dict, StagingRecord | None, str | None]]:
    """يعيد [(الخام، السجل بعد التحقق أو None، رسالة الخطأ)] بترتيب الملف."""
    if len(data) > MAX_FILE_BYTES:
        raise ImportError_("ملف الجرد أكبر من 5 م.ب")
    try:
        items = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ImportError_(f"ملف الجرد ليس JSON صالحاً بترميز UTF-8: {e}") from None
    if not isinstance(items, list):
        raise ImportError_("ملف الجرد يجب أن يكون قائمة سجلات (inventory_staging.json)")
    if len(items) > MAX_ROWS:
        raise ImportError_(f"عدد السجلات أكبر من الحد ({MAX_ROWS})")
    out = []
    for item in items:
        if not isinstance(item, dict):
            out.append(({"value": str(item)[:500]}, None, "السطر ليس سجلاً"))
            continue
        try:
            out.append((item, StagingRecord.model_validate(item), None))
        except ValidationError as e:
            msg = "؛ ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3])
            out.append((item, None, f"سجل غير صالح: {msg}"))
    return out


REVIEW_COLUMNS = {
    "id": "المعرف", "matched_name": "الاسم بعد المطابقة", "matched_phone": "الهاتف بعد المطابقة",
    "approved_category": "التصنيف المعتمد", "duplicate_decision": "قرار التكرار", "reviewer": "المراجع",
    "reviewed_on": "التاريخ",
}


def _split_phones(v: str) -> list[str]:
    return [p.strip() for p in re.split(r"[,،;\n]", v) if p.strip()]


def parse_review_sheet(data: bytes) -> dict[str, ReviewEntry]:
    if len(data) > MAX_FILE_BYTES:
        raise ImportError_("ورقة المراجعة أكبر من 5 م.ب")
    try:
        text_ = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportError_("ورقة المراجعة يجب أن تكون CSV بترميز UTF-8 (احفظها من Excel بصيغة «CSV UTF-8»)") from None
    reader = csv.DictReader(io.StringIO(text_))
    if not reader.fieldnames or REVIEW_COLUMNS["id"] not in reader.fieldnames:
        raise ImportError_("ورقة المراجعة بلا عمود «المعرف»؛ استخدم inventory_review_sheet.csv")
    out: dict[str, ReviewEntry] = {}
    for line in reader:
        key = (line.get(REVIEW_COLUMNS["id"]) or "").strip()
        if not key:
            continue
        g = lambda k: ((line.get(REVIEW_COLUMNS[k]) or "").strip() or None)  # noqa: E731
        phone = g("matched_phone")
        out[key] = ReviewEntry(matched_name=g("matched_name"), matched_phones=_split_phones(phone) if phone else None,
                               approved_category=g("approved_category"), duplicate_decision=g("duplicate_decision"),
                               reviewer=g("reviewer"), reviewed_on=g("reviewed_on"))
    return out


# ---------- التخطيط (بلا كتابة في قاعدة البيانات) ----------

def _categories_by_name(db: Session) -> dict[str, Category]:
    return {normalize_ar(c.name_ar): c for c in db.scalars(select(Category).where(Category.deleted_at.is_(None)))}


def _already_imported(db: Session, keys: list[tuple[str, str]]) -> dict[tuple[str, str], uuid.UUID | None]:
    if not keys:
        return {}
    docs = {d for d, _ in keys}
    rows = db.execute(select(ImportRow.source_document, ImportRow.source_key, ImportRow.company_id)
                      .where(ImportRow.outcome == "imported", ImportRow.source_document.in_(docs)))
    return {(d, k): cid for d, k, cid in rows}


def plan(db: Session, staging: bytes, review_sheet: bytes | None, opts: Options) -> list[RowPlan]:
    opts.validate()
    parsed = parse_staging(staging)
    review = parse_review_sheet(review_sheet) if review_sheet else {}
    cats = _categories_by_name(db)
    active_ids = {c.id for c in cats.values() if c.is_active}
    for heading, cid in opts.category_mapping.items():
        if cid not in active_ids:
            raise ImportError_(f"التصنيف المختار لعنوان «{heading}» غير موجود أو معطّل")
    done = _already_imported(db, [(r.source_document, r.row_id) for _, r, _ in parsed if r])
    seen: set[tuple[str, str]] = set()
    plans: list[RowPlan] = []
    for pos, (raw, rec, err) in enumerate(parsed, start=1):
        if rec is None:
            plans.append(RowPlan(pos, None, raw, "error", err))
            continue
        rv = review.get(rec.row_id)
        p = RowPlan(pos, rec, raw, "imported", review=rv)
        plans.append(p)
        key = (rec.source_document, rec.row_id)
        if key in seen:
            p.outcome, p.message = "error", f"المعرف {rec.row_id} مكرر في الملف"
            continue
        seen.add(key)
        if rec.list_type not in LIST_TYPES:
            p.outcome, p.message = "error", f"نوع قائمة غير معروف: {rec.list_type}"
            continue
        if rec.struck_in_source:
            p.outcome, p.message = "skipped_struck", "السطر مشطوب في الأصل؛ محفوظ هنا للرجوع إليه ولا يُنشئ شركة"
            continue
        if rec.list_type == LIST_UNREGISTERED and not opts.include_unregistered:
            p.outcome = "skipped_unregistered"
            p.message = "من قائمة «شركات الغير مسجلة لدينا»؛ استيرادها بانتظار قرار إداري (تقرير الجرد §8)"
            continue
        if key in done:
            p.outcome = "skipped_already_imported"
            p.message = "استُورد هذا السطر في دفعة سابقة؛ لا يُنشأ سجل ثانٍ"
            p.company = {"existing_company_id": str(done[key]) if done[key] else None}
            continue
        name = (rec.name_as_source or "").strip()
        if not name:
            p.outcome, p.message = "error", "سطر بلا اسم: لا يُنشأ منه سجل"
            continue
        p.company, p.category_id = _company_fields(rec, rv, opts, cats)
    return plans


def _company_fields(rec: StagingRecord, rv: ReviewEntry | None, opts: Options,
                    cats: dict[str, Category]) -> tuple[dict, uuid.UUID | None]:
    reasons = [r for r in rec.review_reasons if r]
    phones: list[str] = []
    unclear: list[str] = []
    source_phones = rv.matched_phones if rv and rv.matched_phones else rec.phones
    for ph in source_phones:
        ph = (ph or "").strip()
        if not ph:
            continue
        if PHONE_OK.fullmatch(ph) and len(ph) <= 40:
            phones.append(ph)
        else:
            unclear.append(ph)
    if unclear:
        reasons.append("هاتف كما ورد فيه خانات غير مقروءة، لم يُحفظ رقماً: " + "، ".join(unclear))

    category_id = None
    heading = rec.sheet_heading_as_source
    if rv and rv.approved_category:
        cat = cats.get(normalize_ar(rv.approved_category))
        if cat and cat.is_active:
            category_id = cat.id
        else:
            reasons.append(f"التصنيف المعتمد في ورقة المراجعة غير موجود أو معطّل في المنظومة: {rv.approved_category}")
    elif heading and heading in opts.category_mapping:
        category_id = opts.category_mapping[heading]
    if category_id is None:
        hint = f"؛ المقترح: {rec.suggested_category}" if rec.suggested_category else ""
        reasons.append(f"التصنيف لم يُعتمد بعد. عنوان الورقة كما ورد: «{heading or 'بلا عنوان'}»{hint}")

    if rv and (rv.reviewer or rv.reviewed_on):
        reasons = [r for r in reasons if r != NOT_MATCHED_REASON]
        reasons.append(f"طوبق مع الأصل الورقي في ورقة المراجعة: {rv.reviewer or '—'} {rv.reviewed_on or ''}".strip())
    if rv and rv.duplicate_decision:
        reasons.append(f"قرار التكرار في ورقة المراجعة (لم يُنفَّذ آلياً): {rv.duplicate_decision}")
    if rec.list_type == LIST_UNREGISTERED:
        reasons.append("من قائمة «شركات الغير مسجلة لدينا»؛ استُوردت بقرار إداري موثق")

    name = rec.name_as_source.strip()
    ref = f"{rec.row_id} · بند {rec.source_item_no or '؟'}"
    if rec.transcription_line:
        ref += f" · سطر التفريغ {rec.transcription_line}"
    return ({
        "legal_name": (rv.matched_name if rv and rv.matched_name else name)[:300],
        "name_as_source": name,
        "activity": rec.activity_as_source,
        "historical_note": rec.historical_note,
        "source_document": rec.source_document,
        "source_page": rec.source_page,
        "source_ref": ref[:100],
        "phones": phones,
        "needs_human_review": True,
        "review_reasons": list(dict.fromkeys(reasons))[:50],
    }, category_id)


def summarize(plans: list[RowPlan]) -> dict:
    counts = {o: 0 for o in OUTCOME_LABELS_AR}
    for p in plans:
        counts[p.outcome] += 1
    counts["total"] = len(plans)
    return counts


def headings(db: Session, plans: list[RowPlan]) -> list[dict]:
    """عناوين الأوراق كما وردت، بعددها والتصنيف المقترح (اقتراح فقط) والتصنيف المطابق له بالاسم إن وُجد."""
    cats = _categories_by_name(db)
    agg: dict[str, dict] = {}
    for p in plans:
        if not p.rec or p.outcome not in ("imported", "skipped_unregistered", "skipped_already_imported"):
            continue
        h = p.rec.sheet_heading_as_source or ""
        a = agg.setdefault(h, {"heading": h, "count": 0, "suggested_category": p.rec.suggested_category,
                               "list_type": p.rec.list_type, "pages": set()})
        a["count"] += 1
        if p.rec.source_page:
            a["pages"].add(p.rec.source_page)
    out = []
    for a in agg.values():
        s = a["suggested_category"]
        cat = cats.get(normalize_ar(s)) if s else None
        out.append({**a, "pages": sorted(a["pages"]), "suggested_category_id": str(cat.id) if cat else None})
    return sorted(out, key=lambda x: (x["list_type"] != LIST_REGISTERED, -x["count"]))


# ---------- التنفيذ ----------

def commit(db: Session, user: User, plans: list[RowPlan], opts: Options, *, file_name: str, file_sha: str,
           review_name: str | None, review_sha: str | None) -> ImportBatch:
    """ينشئ الشركات ثم الدفعة بأعدادها النهائية ثم صفوفها، في المعاملة الحالية (يُثبّتها المستدعي).
    الجدولان للإضافة فقط، فلا يُعدَّل أي منهما بعد إدراجه."""
    created: dict[int, Company] = {}
    for p in plans:
        if p.outcome != "imported":
            continue
        data = dict(p.company)
        phones = data.pop("phones")
        company = Company(created_by=user.id, updated_by=user.id, record_status="pending_review", **data)
        companies_svc.set_phones(company, phones)
        if p.category_id:
            company.categories = [db.get(Category, p.category_id)]
            company.primary_category_id = p.category_id
        company.search_name = companies_svc.build_search_name(company)
        db.add(company)
        db.flush()
        created[p.position] = company
    # التكرار بعد إنشاء الجميع: يشمل الشركات القائمة وشركات الدفعة نفسها. تسجيل اشتباه فقط، لا دمج.
    dup_count = sum(len(companies_svc.record_duplicates(db, c)) for c in created.values())
    counts = summarize(plans)
    counts["duplicate_candidates"] = dup_count
    counts["with_category"] = sum(1 for c in created.values() if c.categories)

    source_docs = {p.rec.source_document for p in plans if p.rec}
    batch = ImportBatch(source_document=" / ".join(sorted(source_docs))[:300] or file_name[:300],
                        file_name=file_name[:300], file_sha256=file_sha, review_file_name=review_name,
                        review_file_sha256=review_sha, options=opts.as_json(), counts=counts, note=opts.note,
                        created_by=user.id, created_at=utcnow())
    db.add(batch)
    db.flush()
    for p in plans:
        rec = p.rec
        company_id = created[p.position].id if p.position in created else None
        if p.outcome == "skipped_already_imported" and p.company and p.company.get("existing_company_id"):
            company_id = uuid.UUID(p.company["existing_company_id"])
        db.add(ImportRow(
            batch_id=batch.id, position=p.position,
            source_document=rec.source_document if rec else batch.source_document,
            source_key=p.key[:50], source_page=rec.source_page if rec else None,
            list_type=rec.list_type[:40] if rec else None, sheet_heading=rec.sheet_heading_as_source if rec else None,
            name_as_source=rec.name_as_source if rec else None, outcome=p.outcome, message=p.message,
            raw=p.raw, review=p.review.as_dict() if p.review else None, company_id=company_id))
    db.flush()
    return batch


def row_company_state(db: Session, company_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    """حالة الشركات المرتبطة بصفوف الاستيراد: لطابور المراجعة البشرية."""
    if not company_ids:
        return {}
    out = {c.id: {"record_status": c.record_status, "needs_human_review": c.needs_human_review,
                  "legal_name": c.legal_name, "deleted": c.deleted_at is not None, "open_duplicates": 0}
           for c in db.scalars(select(Company).where(Company.id.in_(company_ids)))}
    for a, b in db.execute(select(DuplicateCandidate.company_a_id, DuplicateCandidate.company_b_id)
                           .where(DuplicateCandidate.status == "open",
                                  (DuplicateCandidate.company_a_id.in_(company_ids))
                                  | (DuplicateCandidate.company_b_id.in_(company_ids)))):
        for x in (a, b):
            if x in out:
                out[x]["open_duplicates"] += 1
    return out
