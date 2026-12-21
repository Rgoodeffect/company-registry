"""تطبيع النص العربي للبحث وكشف التكرار، وتطبيع أرقام الهواتف.

التطبيع يُستخدم للمقارنة والبحث فقط؛ الاسم الأصلي يُحفظ كما ورد ولا يُعدَّل.
"""
from __future__ import annotations

import re

_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")  # تشكيل وتطويل
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي",
                          "ک": "ك", "ی": "ي"})
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")

# كلمات عامة لا تميّز شركة عن أخرى (بعد التطبيع)
GENERIC_WORDS = frozenset(normalize for normalize in [
    "شركه", "ش", "الشركه", "مؤسسه", "المؤسسه", "مكتب", "مجموعه", "للتامين", "للاستيراد", "لاستيراد",
    "الاستيراد", "الدوليه", "الليبيه", "العامه", "المحدوده", "للخدمات", "لخدمات", "الخدمات", "و",
    "للمقاولات", "المقاولات", "العقاريه", "العقاري", "السيارات", "للتدريب", "والتدريب", "ليبيا",
    "للتجاره", "التجاريه", "ذات", "المسؤوليه", "مساهمه", "شركاه", "وشركاه",
])


def normalize_ar(text: str | None) -> str:
    """يوحّد الهمزات والتاء المربوطة والألف المقصورة ويزيل التشكيل والتطويل والرموز."""
    if not text:
        return ""
    s = _DIACRITICS.sub("", text).translate(_ARABIC_DIGITS).translate(_LETTERS).lower()
    s = _NON_WORD.sub(" ", s).replace("_", " ")
    return _SPACES.sub(" ", s).strip()


def core_tokens(name: str | None) -> frozenset[str]:
    """كلمات الاسم المميِّزة بعد إزالة أداة التعريف والكلمات العامة (لاكتشاف الأسماء المتشابهة)."""
    out = set()
    for t in normalize_ar(name).split():
        if t in GENERIC_WORDS or len(t) < 2:
            continue
        stripped = re.sub(r"^(ال|لل|ل)(?=..)", "", t)
        out.add(stripped)
    return frozenset(out)


def normalize_phone(raw: str | None) -> str:
    """يعيد الأرقام فقط مع توحيد مفتاح ليبيا: +218 / 00218 → 0. لا يخمّن أرقاماً ناقصة."""
    if not raw:
        return ""
    digits = re.sub(r"\D", "", raw.translate(_ARABIC_DIGITS))
    if digits.startswith("00218"):
        digits = "0" + digits[5:]
    elif digits.startswith("218") and len(digits) == 12:
        digits = "0" + digits[3:]
    return digits


def is_valid_libyan_phone(normalized: str) -> bool:
    return re.fullmatch(r"0\d{9}", normalized) is not None
