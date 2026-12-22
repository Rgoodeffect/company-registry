"""منطق الشركات: التطبيع، كشف التكرار (دون دمج)، فروق التعديل للتدقيق."""
from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.arabic import core_tokens, normalize_ar, normalize_phone
from app.models import Company, CompanyPhone, DuplicateCandidate, company_categories

AUDITED_FIELDS = (
    "file_no", "legal_name", "trade_name", "name_as_source", "commercial_reg_no", "tax_no", "legal_form",
    "activity", "address", "city", "email", "authorized_person", "notes", "historical_note", "source_document",
    "source_page", "source_ref", "needs_human_review", "review_reasons", "record_status",
)


def build_search_name(c: Company) -> str:
    parts = {normalize_ar(x) for x in (c.legal_name, c.trade_name, c.name_as_source) if x}
    return " | ".join(sorted(p for p in parts if p))


def snapshot(c: Company) -> dict:
    data = {f: getattr(c, f) for f in AUDITED_FIELDS}
    data["phones"] = [p.number_raw for p in c.phones]
    data["categories"] = sorted(cat.code for cat in c.categories)
    data["primary_category_id"] = str(c.primary_category_id) if c.primary_category_id else None
    return data


def diff(before: dict, after: dict) -> dict:
    return {k: {"from": before.get(k), "to": after.get(k)} for k in after if before.get(k) != after.get(k)}


def set_phones(c: Company, raws: Iterable[str]) -> None:
    c.phones = [CompanyPhone(number_raw=r.strip(), number_normalized=normalize_phone(r), position=i)
                for i, r in enumerate(raws) if r and r.strip()]


def _pair(a: uuid.UUID, b: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    return (a, b) if str(a) < str(b) else (b, a)


def find_duplicate_reasons(db: Session, c: Company) -> list[tuple[uuid.UUID, str, str]]:
    """يعيد [(company_id الآخر, السبب, التفصيل)] للشركات النشطة المشتبه بتكرارها مع c."""
    found: dict[tuple[uuid.UUID, str], str] = {}
    alive = Company.deleted_at.is_(None)

    my_names = {normalize_ar(x) for x in (c.legal_name, c.trade_name, c.name_as_source) if x}
    my_tokens = [t for t in (core_tokens(x) for x in (c.legal_name, c.trade_name)) if t]
    phones = {p.number_normalized for p in c.phones if len(p.number_normalized) >= 9}

    # مرشحون بالاسم: من يشترك في أي كلمة مميزة (تصفية أولية في SQL ثم مقارنة دقيقة)
    probe_tokens = {t for ts in my_tokens for t in ts}
    if probe_tokens or my_names:
        conds = [Company.search_name.contains(t) for t in probe_tokens] + \
                [Company.search_name.contains(n) for n in my_names]
        for other in db.scalars(select(Company).where(alive, Company.id != c.id, or_(*conds))):
            other_names = {normalize_ar(x) for x in (other.legal_name, other.trade_name, other.name_as_source) if x}
            if my_names & other_names:
                found[(other.id, "same_name")] = sorted(my_names & other_names)[0]
                continue
            other_tokens = [t for t in (core_tokens(x) for x in (other.legal_name, other.trade_name)) if t]
            if any(a == b for a in my_tokens for b in other_tokens):
                found[(other.id, "similar_name")] = f"{c.legal_name} ≈ {other.legal_name}"

    if phones:
        q = (select(CompanyPhone.company_id, CompanyPhone.number_normalized)
             .join(Company, Company.id == CompanyPhone.company_id)
             .where(alive, Company.id != c.id, CompanyPhone.number_normalized.in_(phones)))
        for other_id, num in db.execute(q):
            found[(other_id, "same_phone")] = num

    for field, reason in (("commercial_reg_no", "same_commercial_reg_no"), ("tax_no", "same_tax_no")):
        val = getattr(c, field)
        if val:
            col = getattr(Company, field)
            # فحص يشمل المحذوفة أيضاً للتنبيه؛ قيد التفرّد يمنع التكرار بين النشطة
            for other_id in db.scalars(select(Company.id).where(col == val, Company.id != c.id)):
                found[(other_id, reason)] = val
    return [(oid, reason, detail) for (oid, reason), detail in found.items()]


def record_duplicates(db: Session, c: Company) -> list[DuplicateCandidate]:
    """يسجل اشتباهات جديدة (مفتوحة). لا يعيد فتح ما بتّ فيه موظف، ولا يدمج شيئاً."""
    created = []
    for other_id, reason, detail in find_duplicate_reasons(db, c):
        a, b = _pair(c.id, other_id)
        exists = db.scalar(select(DuplicateCandidate).where(
            DuplicateCandidate.company_a_id == a, DuplicateCandidate.company_b_id == b,
            DuplicateCandidate.reason == reason))
        if exists is None:
            dc = DuplicateCandidate(company_a_id=a, company_b_id=b, reason=reason, detail=str(detail)[:300])
            db.add(dc)
            created.append(dc)
    db.flush()
    return created


RECORD_STATUS_LABELS_AR = {"pending_review": "بانتظار المراجعة", "verified": "معتمدة البيانات"}


def text_condition(q: str):
    """شرط البحث النصي الموحد: الاسم (بعد التطبيع العربي، كل الكلمات)، أو رقم الملف/السجل/الضريبي مطابقاً،
    أو جزء من رقم هاتف (4 أرقام فأكثر). None إن كان النص فارغاً."""
    if not q or not q.strip():
        return None
    text_q = normalize_ar(q)
    digits = normalize_phone(q)
    alts = []
    if text_q:
        alts.append(and_(*[Company.search_name.contains(t) for t in text_q.split()]))
    raw = q.strip()
    alts += [Company.file_no == raw, Company.commercial_reg_no == raw, Company.tax_no == raw]
    if len(digits) >= 4:
        alts.append(Company.id.in_(select(CompanyPhone.company_id)
                                   .where(CompanyPhone.number_normalized.contains(digits))))
    return or_(*alts)


def filter_conditions(*, q=None, category_id=None, record_status=None, needs_review=None, city=None,
                      has_open_duplicates=None, deleted: bool = False) -> list:
    conds = [Company.deleted_at.is_not(None) if deleted else Company.deleted_at.is_(None)]
    tc = text_condition(q)
    if tc is not None:
        conds.append(tc)
    if category_id:
        conds.append(Company.id.in_(select(company_categories.c.company_id)
                                    .where(company_categories.c.category_id == category_id)))
    if record_status:
        conds.append(Company.record_status == record_status)
    if needs_review is not None:
        conds.append(Company.needs_human_review.is_(needs_review))
    if city:
        conds.append(Company.city == city.strip())
    if has_open_duplicates is not None:
        open_ids = select(DuplicateCandidate.company_a_id).where(DuplicateCandidate.status == "open").union(
            select(DuplicateCandidate.company_b_id).where(DuplicateCandidate.status == "open"))
        conds.append(Company.id.in_(open_ids) if has_open_duplicates else Company.id.not_in(open_ids))
    return conds
