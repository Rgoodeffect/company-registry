"""فحص الملف المرفوع: النوع الحقيقي من البايتات الأولى، والحجم، والمحتوى الخطر، واسم الملف."""
from __future__ import annotations

import re
import unicodedata

MIME_EXT = {
    "application/pdf": {".pdf"},
    "image/jpeg": {".jpg", ".jpeg"},
    "image/png": {".png"},
}
SUPPORTED_MIME = tuple(MIME_EXT)

# عناصر PDF تسمح بتنفيذ أو تضمين ملفات
_PDF_DANGEROUS = [rb"/JavaScript", rb"/JS\b", rb"/Launch", rb"/EmbeddedFile", rb"/RichMedia", rb"/XFA",
                  rb"/SubmitForm", rb"/ImportData"]


class FileRejected(Exception):
    def __init__(self, message_ar: str, code: str):
        super().__init__(message_ar)
        self.message_ar = message_ar
        self.code = code


def sniff_mime(data: bytes) -> str | None:
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


def safe_filename(name: str | None) -> str:
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFC", name)
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")  # بلا محارف تحكم أو اتجاه مخفية
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name or "file")[:200]


def _pdf_dangerous(data: bytes) -> str | None:
    # الأسماء في PDF قد تُرمَّز بـ #xx (مثل /J#61vaScript)
    normalized = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), data)
    for pat in _PDF_DANGEROUS:
        if re.search(pat, normalized):
            return pat.decode().replace("\\b", "")
    return None


def inspect(data: bytes, filename: str | None, allowed_mime: list[str], max_bytes: int) -> tuple[str, str]:
    """يعيد (mime, اسم آمن) أو يرفع FileRejected."""
    if not data:
        raise FileRejected("الملف فارغ", "empty")
    if len(data) > max_bytes:
        raise FileRejected(f"حجم الملف يتجاوز الحد المسموح ({max_bytes // (1024 * 1024)} ميغابايت)", "too_large")
    mime = sniff_mime(data)
    if mime is None:
        raise FileRejected("نوع الملف غير مدعوم أو لا يطابق محتواه. المسموح: PDF أو JPEG أو PNG", "unknown_type")
    if mime not in allowed_mime:
        raise FileRejected("نوع الملف غير مسموح لهذا النوع من المستندات", "type_not_allowed")
    name = safe_filename(filename)
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in MIME_EXT[mime]:
        raise FileRejected("امتداد الملف لا يطابق محتواه الحقيقي", "extension_mismatch")
    if mime == "application/pdf":
        found = _pdf_dangerous(data)
        if found:
            raise FileRejected(f"ملف PDF يحتوي عناصر نشطة غير مسموحة ({found})", "active_content")
        if b"%%EOF" not in data[-2048:]:
            raise FileRejected("ملف PDF تالف أو غير مكتمل", "corrupt")
    return mime, name
