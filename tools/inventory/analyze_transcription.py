"""تحليل تفريغ أصل الجرد (inventory_transcription.psv).

المخرجات:
  - inventory_staging.json : سجلات جاهزة لأداة الاستيراد، كلها needs_human_review=true
  - inventory_review_sheet.csv : ورقة مراجعة بشرية (UTF-8 BOM)
  - analysis.json : أعداد ومجموعات تكرار محتملة ومقارنة مع التفريغ السابق (HTML)

لا يدمج أي سجل ولا يصحح أي اسم ولا يستنتج حالة مستند أو تاريخ صلاحية.
الاستخدام: python3 -I analyze_transcription.py <psv> <seed_from_html.json> <out_dir>
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

FLAG_REASONS = {
    "NAME_UNCLEAR": "قراءة الاسم غير مؤكدة",
    "PHONE_UNCLEAR": "رقم هاتف فيه خانة غير مقروءة أو معدّلة",
    "PHONE_INCOMPLETE": "رقم هاتف ناقص في الأصل",
    "PHONE_NONE": "الهاتف غير مدون في الأصل (لا يوجد/شرطة)",
    "INTL_PHONE": "رقم دولي",
    "STRUCK": "السطر مشطوب في الأصل",
    "NOTE_STRUCK": "في الملاحظة كلام مشطوب",
    "HEADING_INFERRED": "الصفحة بلا عنوان؛ التصنيف مستنتج من الصفحة السابقة",
    "ITEM_NO_UNCLEAR": "رقم البند غير واضح",
    "DITTO": "الملاحظة مأخوذة من علامة تكرار (〃)",
    "DITTO_NO_ORIGIN": "علامات تكرار بلا نص أصلي تُحيل إليه",
    "UNREGISTERED_LIST": "من قائمة «شركات الغير مسجلة لدينا»",
}

# ربط عناوين الأوراق بالتصنيفات المقترحة (اقتراح للمراجعة، لا يُعتمد آلياً)
HEADING_TO_CATEGORY = {
    "تأمين": "تأمين",
    "خدمات نفطية (1)": "خدمات نفطية",
    "خدمات نفطية (5)": "خدمات نفطية",
    "غير معنونة (③/②)": None,
    "مقاولات": "مقاولات",
    "شركات الاستيراد": "استيراد",
    "خدمات عامة": "خدمات عامة",
    "الأمن والسلامة": "الأمن والسلامة",
    "تقنية المعلومات": "تقنية المعلومات",
    "شركات الدعاية والإعلان والتدريب": "الدعاية والإعلان والتدريب",
    "شركات التفتيش": "التفتيش",
    "شركات الغير مسجلة لدينا": None,  # النشاط في عمود الملاحظة
}

GENERIC_WORDS = {
    "شركة", "ش", "الشركة", "للتأمين", "للاستيراد", "لاستيراد", "الاستيراد", "الدولية", "الليبية",
    "العامة", "المحدودة", "للخدمات", "لخدمات", "الخدمات", "و", "للمقاولات", "العقارية", "العقاري",
    "السيارات", "للتدريب", "والتدريب", "ليبيا", "للتجارة", "التجارية", "مكتب",
}


def norm_ar(s: str) -> str:
    s = re.sub(r"[\u064B-\u0652\u0640]", "", s)  # تشكيل وتطويل
    s = re.sub(r"[إأآٱ]", "ا", s)
    s = s.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def core_tokens(name: str) -> frozenset[str]:
    toks = []
    for t in norm_ar(name).split():
        if t in {norm_ar(g) for g in GENERIC_WORDS} or len(t) < 2:
            continue
        toks.append(re.sub(r"^(ال|لل|ل)", "", t) or t)
    return frozenset(toks)


def phone_is_usable(p: str) -> bool:
    return "?" not in p and (re.fullmatch(r"0\d{9}", p) is not None or p.startswith("00"))


def parse(psv: Path) -> list[dict]:
    rows = []
    for ln, line in enumerate(psv.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = [x.strip() for x in line.split("|")]
        if len(parts) != 8:
            raise SystemExit(f"سطر {ln}: عدد الأعمدة {len(parts)} بدل 8")
        page, heading, item_no, name, phones, note, flags, remark = parts
        flags_l = [f for f in flags.split(",") if f]
        unknown = set(flags_l) - FLAG_REASONS.keys()
        if unknown:
            raise SystemExit(f"سطر {ln}: وسوم غير معروفة {unknown}")
        phones_l = [p for p in phones.split(",") if p]
        for p in phones_l:
            if not re.fullmatch(r"[0-9?]+", p):
                raise SystemExit(f"سطر {ln}: هاتف غير صالح {p!r}")
            if not phone_is_usable(p) and not {"PHONE_UNCLEAR", "PHONE_INCOMPLETE"} & set(flags_l):
                raise SystemExit(f"سطر {ln}: هاتف غير مكتمل {p!r} دون وسم")
        rows.append({
            "source_line": ln, "source_page": int(page), "sheet_heading": heading,
            "item_no": item_no or None, "name_as_source": name, "phones": phones_l,
            "note_as_source": note, "flags": flags_l, "reader_remark": remark,
        })
    return rows


def main() -> None:
    psv, seed_path, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    rows = parse(psv)
    for i, r in enumerate(rows, 1):
        r["row_id"] = f"INV-{i:03d}"
        r["is_struck"] = "STRUCK" in r["flags"]
        r["list_type"] = "unregistered" if "UNREGISTERED_LIST" in r["flags"] else "registered_inventory"

    active = [r for r in rows if not r["is_struck"]]
    reg = [r for r in active if r["list_type"] == "registered_inventory"]
    unreg = [r for r in active if r["list_type"] == "unregistered"]

    # --- مرشحو التكرار (لا دمج) ---
    groups: list[dict] = []
    by_name = defaultdict(list)
    for r in active:
        if "..." not in r["name_as_source"] and "?" not in r["name_as_source"]:
            by_name[norm_ar(r["name_as_source"])].append(r["row_id"])
    for n, ids in by_name.items():
        if len(ids) > 1:
            groups.append({"type": "same_name", "key": n, "rows": ids})
    by_phone = defaultdict(list)
    for r in active:
        for p in r["phones"]:
            if phone_is_usable(p):
                by_phone[p].append(r["row_id"])
    for p, ids in by_phone.items():
        ids = sorted(set(ids))
        if len(ids) > 1:
            groups.append({"type": "same_phone", "key": p, "rows": ids})
    named = [(r["row_id"], norm_ar(r["name_as_source"]), core_tokens(r["name_as_source"]))
             for r in active if "..." not in r["name_as_source"]]
    for (a, na, ta), (b, nb, tb) in combinations(named, 2):
        if ta and ta == tb and na != nb:
            groups.append({"type": "similar_name", "key": " ".join(sorted(ta)), "rows": [a, b]})

    dup_reasons = defaultdict(list)
    for g in groups:
        for rid in g["rows"]:
            others = [x for x in g["rows"] if x != rid]
            label = {"same_name": "اسم مطابق", "same_phone": f"نفس الهاتف {g['key']}",
                     "similar_name": "اسم متشابه"}[g["type"]]
            dup_reasons[rid].append(f"احتمال تكرار ({label}) مع {', '.join(others)}")

    # --- مقارنة مع التفريغ السابق (HTML) ---
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    src_by_name = defaultdict(list)
    for r in active:
        src_by_name[norm_ar(r["name_as_source"])].append(r)
    src_phones = {p: r for r in active for p in r["phones"]}
    cmp_rows = []
    for s in seed:
        n = norm_ar(s["name"])
        hit = src_by_name.get(n)
        s_phones = [p for p in re.split(r"\s*/\s*", s["phone"]) if re.fullmatch(r"\d+", p)]
        via_phone = next((src_phones[p] for p in s_phones if p in src_phones), None)
        match = hit[0] if hit else via_phone
        entry = {"html_id": s["id"], "html_name": s["name"], "html_category": s["category"],
                 "html_phone": s["phone"], "html_page": s["source_page"]}
        if not match:
            entry["result"] = "لم يُعثر عليه في الأصل"
        else:
            diffs = []
            if norm_ar(match["name_as_source"]) != n:
                diffs.append(f"الاسم في الأصل: {match['name_as_source']}")
            if s_phones and sorted(s_phones) != sorted(match["phones"]):
                diffs.append(f"الهاتف في الأصل: {'، '.join(match['phones']) or 'غير مدون'}")
            cat = HEADING_TO_CATEGORY.get(match["sheet_heading"])
            if cat and core_tokens(cat) != core_tokens(s["category"]):
                diffs.append(f"عنوان الورقة في الأصل: {match['sheet_heading']}")
            if match["source_page"] != s["source_page"]:
                diffs.append(f"صفحة PDF: {match['source_page']}")
            entry.update(result="مطابق" if not diffs else "مختلف", source_row=match["row_id"], diffs=diffs)
        cmp_rows.append(entry)

    # --- الملف المرحلي ---
    staging = []
    for r in rows:
        reasons = ["لم يُطابَق بعد مع الأصل الورقي بواسطة موظف"]
        reasons += [FLAG_REASONS[f] for f in r["flags"] if f not in ("DITTO",)]
        if r["reader_remark"]:
            reasons.append("ملاحظة القارئ: " + r["reader_remark"])
        reasons += dup_reasons.get(r["row_id"], [])
        is_unreg = r["list_type"] == "unregistered"
        staging.append({
            "row_id": r["row_id"],
            "name_as_source": r["name_as_source"],
            "sheet_heading_as_source": r["sheet_heading"],
            "suggested_category": (None if is_unreg else HEADING_TO_CATEGORY.get(r["sheet_heading"])),
            "activity_as_source": r["note_as_source"] if is_unreg else None,
            "phones": [p for p in r["phones"]],
            "historical_note": None if is_unreg else r["note_as_source"],
            "historical_note_from_ditto": "DITTO" in r["flags"],
            "list_type": r["list_type"],
            "struck_in_source": r["is_struck"],
            "source_document": "قائمة_جرد_الشركات_اليدوية.pdf",
            "source_page": r["source_page"],
            "source_item_no": r["item_no"],
            "transcription_line": r["source_line"],
            "flags": r["flags"],
            "needs_human_review": True,
            "review_reasons": reasons,
            "record_status": "imported_pending_review",
        })

    out.mkdir(parents=True, exist_ok=True)
    (out / "inventory_staging.json").write_text(json.dumps(staging, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(out / "inventory_review_sheet.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["المعرف", "صفحة PDF", "رقم البند", "عنوان الورقة", "الاسم كما ورد", "الهواتف كما وردت",
                    "ملاحظة/نشاط كما ورد", "نوع القائمة", "مشطوب", "أسباب المراجعة",
                    "الاسم بعد المطابقة", "الهاتف بعد المطابقة", "التصنيف المعتمد", "قرار التكرار", "المراجع", "التاريخ"])
        for s in staging:
            w.writerow([s["row_id"], s["source_page"], s["source_item_no"] or "", s["sheet_heading_as_source"],
                        s["name_as_source"], " ، ".join(s["phones"]),
                        s["activity_as_source"] or s["historical_note"] or "",
                        "غير مسجلة لدينا" if s["list_type"] == "unregistered" else "جرد المسجلين",
                        "نعم" if s["struck_in_source"] else "", " | ".join(s["review_reasons"]),
                        "", "", "", "", "", ""])

    def flag_count(rs, f):
        return sum(f in r["flags"] for r in rs)

    pages_with = Counter(r["source_page"] for r in rows)
    analysis = {
        "total_lines_transcribed": len(rows),
        "struck_lines": len(rows) - len(active),
        "active_records": len(active),
        "registered_inventory_records": len(reg),
        "unregistered_list_records": len(unreg),
        "pages_with_records": dict(sorted(pages_with.items())),
        "duplicate_scan_pages": {"5": "3", "8": "14 (مدارة)", "10": "11", "13": "9"},
        "by_heading_registered": dict(Counter(r["sheet_heading"] for r in reg).most_common()),
        "by_activity_unregistered": dict(Counter(r["note_as_source"] for r in unreg).most_common()),
        "notes_registered": dict(Counter(r["note_as_source"] for r in reg).most_common()),
        "flags_active": {f: flag_count(active, f) for f in FLAG_REASONS},
        "records_with_specific_issue": sum(
            any(f not in ("DITTO", "HEADING_INFERRED", "UNREGISTERED_LIST") for f in r["flags"]) or r["row_id"] in dup_reasons
            for r in active),
        "duplicate_groups": groups,
        "html_comparison": {
            "html_records": len(seed),
            "summary": dict(Counter(c["result"] for c in cmp_rows)),
            "rows": cmp_rows,
        },
    }
    (out / "analysis.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in analysis.items() if k not in ("duplicate_groups", "html_comparison")},
                     ensure_ascii=False, indent=1))
    print("duplicate groups:", Counter(g["type"] for g in groups))
    print("html:", analysis["html_comparison"]["summary"])


if __name__ == "__main__":
    main()
