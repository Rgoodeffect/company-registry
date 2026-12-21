"""توليد ملف الشهادة PDF (عربي، من اليمين إلى اليسار) مع رمز QR للتحقق.

- كل قيمة تُهرَّب قبل إدراجها في HTML.
- لا يُجلب أي مورد خارجي (url_fetcher يرفض كل شيء): الخط من النظام، وQR مضمّن SVG.
- النص الرسمي وشعار الجهة والتوقيعات قرار إداري: يُطبع النص من الإعداد certificate.statement_ar إن ضُبط،
  وإلا تُطبع البيانات فقط. خانة «الختم والتوقيع» فارغة للتوقيع اليدوي.
- خارج الإنتاج تحمل كل شهادة علامة «نسخة تجريبية — غير معتمدة».
"""
from __future__ import annotations

from datetime import date
from html import escape

import segno
from weasyprint import HTML

ORG_NAME = "شركة ليبيا للنفط المشتركة"
DEPT_NAME = "إدارة الاستثمار والتخطيط الاستراتيجي"
TITLE = "شهادة تسجيل شركة"
REQUEST_TYPES_AR = {"new": "تسجيل جديد", "renewal": "تجديد"}

CSS = """
@page { size: A4; margin: 14mm; }
* { box-sizing: border-box; }
body { font-family: "Amiri", "Noto Naskh Arabic", "DejaVu Sans", serif; direction: rtl; color: #1a1a1a;
       font-size: var(--fs, 11.5pt); line-height: 1.35; margin: 0; }
.frame { border: 2.5pt double #2c4a6b; padding: 7mm 11mm; min-height: 267mm; }
header { text-align: center; border-bottom: 1pt solid #2c4a6b; padding-bottom: 3mm; margin-bottom: 3mm; }
header .org { font-size: 17pt; font-weight: bold; }
header .dept { font-size: 13pt; }
h1 { text-align: center; font-size: 22pt; margin: 2mm 0 1mm; color: #2c4a6b; }
.serial { text-align: center; font-size: 12pt; margin-bottom: 4mm; }
.serial span, .ltr { direction: ltr; unicode-bidi: isolate; font-family: "DejaVu Sans Mono", monospace;
                     font-size: 11pt; }
.statement { margin: 0 0 4mm; line-height: 1.7; text-align: justify; white-space: pre-wrap; }
table { width: 100%; border-collapse: collapse; margin-bottom: 4mm; }
th, td { border: 0.6pt solid #9aa9b8; padding: 1.2mm 3mm; text-align: right; vertical-align: top; }
th { width: 34%; background: #eef2f6; font-weight: bold; }
.dates td, .dates th { text-align: center; width: auto; }
.replaces { border: 1pt solid #b36b00; background: #fff6e8; padding: 2mm 4mm; margin-bottom: 4mm; }
table.foot, table.foot td { border: none; padding: 0; margin: 4mm 0 0; }
td.sign-cell { vertical-align: bottom; }
.sign { width: 64mm; height: 24mm; border: 0.6pt dashed #9aa9b8; text-align: center; padding-top: 2mm;
        color: #555; font-size: 11pt; }
td.qr { text-align: center; font-size: 9.5pt; color: #444; width: 52mm; }
.qr svg { width: 26mm; height: 26mm; }
.watermark { position: fixed; top: 120mm; left: 0; right: 0; text-align: center; font-size: 46pt;
             color: rgba(200, 0, 0, 0.13); transform: rotate(-30deg); font-weight: bold; z-index: -1; }
"""


def _no_fetch(url: str, *args, **kwargs):
    raise ValueError(f"external resources are not allowed in certificates: {url[:60]}")


def _row(label: str, value) -> str:
    if value in (None, "", []):
        return ""
    if isinstance(value, list):
        value = "، ".join(value)
    return f"<tr><th>{escape(label)}</th><td>{escape(str(value))}</td></tr>"


def _ltr(value: str) -> str:
    return f'<span class="ltr">{escape(value)}</span>'


def build_html(*, serial_no: str, snapshot: dict, issue_date: date, expiry_date: date, verify_url: str,
               statement: str | None, test_copy: bool) -> str:
    qr_svg = segno.make(verify_url, error="m").svg_inline(scale=4, border=2)
    rows = "".join([
        _row("الاسم القانوني", snapshot.get("legal_name")),
        _row("الاسم التجاري", snapshot.get("trade_name")),
        _row("رقم الملف", snapshot.get("file_no")),
        _row("رقم السجل التجاري", snapshot.get("commercial_reg_no")),
        _row("الرقم الضريبي", snapshot.get("tax_no")),
        _row("الشكل القانوني", snapshot.get("legal_form")),
        _row("التصنيف", snapshot.get("categories")),
        _row("النشاط", snapshot.get("activity")),
        _row("المدينة", snapshot.get("city")),
        _row("العنوان", snapshot.get("address")),
        _row("رقم الطلب", snapshot.get("request_no")),
        _row("نوع الطلب", REQUEST_TYPES_AR.get(snapshot.get("request_type"), snapshot.get("request_type"))),
    ])
    replaces = ""
    if snapshot.get("replaces_serial_no"):
        replaces = (f'<div class="replaces">تحل هذه الشهادة محل الشهادة رقم '
                    f'{_ltr(snapshot["replaces_serial_no"])}، التي لم تعد صالحة.</div>')
    statement_html = f'<div class="statement">{escape(statement)}</div>' if statement else ""
    watermark = '<div class="watermark">نسخة تجريبية — غير معتمدة</div>' if test_copy else ""
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>{escape(TITLE)} {escape(serial_no)}</title>
<style>{CSS}</style></head><body>{watermark}
<div class="frame">
  <header><div class="org">{escape(ORG_NAME)}</div><div class="dept">{escape(DEPT_NAME)}</div></header>
  <h1>{escape(TITLE)}</h1>
  <div class="serial">الرقم المتسلسل: <span>{escape(serial_no)}</span></div>
  {replaces}
  {statement_html}
  <table>{rows}</table>
  <table class="dates"><tr><th>تاريخ الإصدار</th><th>تاريخ الانتهاء</th></tr>
    <tr><td>{_ltr(issue_date.isoformat())}</td><td>{_ltr(expiry_date.isoformat())}</td></tr></table>
  <table class="foot"><tr>
    <td class="sign-cell"><div class="sign">الختم والتوقيع</div></td>
    <td class="qr">{qr_svg}<div>للتحقق من صحة الشهادة وحالتها امسح الرمز</div></td>
  </tr></table>
</div></body></html>"""


# أحجام خط متدرجة: إن لم تتسع البيانات (نص رسمي طويل أو نشاط طويل) في صفحة واحدة يُصغَّر الخط.
# لا يُقص أي نص أبداً؛ إن لم تكفِ أصغر درجة تمتد الشهادة إلى صفحة ثانية.
FONT_STEPS = ("11.5pt", "10.5pt", "9.5pt", "8.5pt")


def render_certificate_pdf(**kwargs) -> bytes:
    html = build_html(**kwargs)
    for i, fs in enumerate(FONT_STEPS):
        doc = HTML(string=html.replace("<body>", f'<body style="--fs: {fs}">', 1),
                   url_fetcher=_no_fetch).render()
        if len(doc.pages) == 1 or i == len(FONT_STEPS) - 1:
            return doc.write_pdf()
    raise AssertionError("unreachable")
