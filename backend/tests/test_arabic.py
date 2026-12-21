import pytest

from app.core.arabic import core_tokens, is_valid_libyan_phone, normalize_ar, normalize_phone


@pytest.mark.parametrize("a,b", [
    ("الأعمار الجديد", "الاعمار الجديد"),
    ("إعمار صرمان", "اعمار صرمان"),
    ("الإسلامية", "الاسلاميه"),
    ("مآب", "ماب"),
    ("مُستوفيـــة", "مستوفيه"),
    ("الكفاءة الأولى", "الكفاءه الاولي"),
    ("ش/ الصفوة", "ش الصفوه"),
    ("١٢٣", "123"),
])
def test_normalize_equivalences(a, b):
    assert normalize_ar(a) == normalize_ar(b)


def test_normalize_keeps_distinct_names_distinct():
    assert normalize_ar("قصر الجبال") != normalize_ar("قصر الجمال")


def test_core_tokens_ignore_generic_words_and_article():
    assert core_tokens("شركة الصحاري للتأمين") == core_tokens("صحاري")
    assert core_tokens("ش/ شعار التشييد") == core_tokens("شعار التشييد")
    assert core_tokens("الشركة الليبية") == frozenset()


@pytest.mark.parametrize("raw,expected", [
    ("091.2401313", "0912401313"),
    ("091-2401313", "0912401313"),
    ("+218 91 240 1313", "0912401313"),
    ("00218912401313", "0912401313"),
    ("٠٩١٢٤٠١٣١٣", "0912401313"),
    ("0021674101100", "0021674101100"),  # رقم تونسي يبقى كما هو
    ("091442582", "091442582"),  # ناقص: لا يُكمَّل
    ("", ""),
])
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


def test_phone_kept_as_text_with_leading_zero():
    assert normalize_phone("0214626930").startswith("0")
    assert is_valid_libyan_phone("0214626930") and not is_valid_libyan_phone("091442582")
