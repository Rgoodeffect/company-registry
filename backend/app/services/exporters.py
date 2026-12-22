"""تصدير التقارير: CSV وExcel وPDF.

- CSV: UTF-8 مع BOM (حتى يفتحه Excel بالعربية سليمة)، وفواصل أسطر CRLF.
  الخلايا النصية التي تبدأ بـ = + - @ أو Tab/CR تُسبق بفاصلة عليا (') لمنع حقن الصيغ في برامج الجداول.
- Excel: ورقة من اليمين إلى اليسار، والنصوص تُكتب نصوصاً دائماً (لا تُفسَّر صيغة أبداً، فلا حاجة لتعديلها)،
  والتواريخ تواريخ حقيقية. ورقة ثانية بمعلومات التقرير (المُعِد، الوقت، الفلاتر، العدد).
- PDF: A4 أفقي، عربي من اليمين إلى اليسار، رأس الجدول يتكرر في كل صفحة، وترقيم «صفحة س من ص».
"""
from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from html import escape

from app.core.time import local_tz
from app.services.reports import Column

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass
class ExportMeta:
    title: str
    generated_at: datetime
    generated_by: str
    filters: list[tuple[str, str]]
    total: int
    org: str = "شركة ليبيا للنفط المشتركة — إدارة الاستثمار والتخطيط الاستراتيجي"


def fmt(value, col: Column) -> str:
    """القيمة نصاً كما تظهر للمستخدم."""
    if value is None:
        return ""
    if col.type == "bool":
        return "نعم" if value else "لا"
    if col.type == "datetime" and isinstance(value, datetime):
        return value.astimezone(local_tz()).strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _csv_safe(s: str) -> str:
    return "'" + s if s.startswith(FORMULA_START) else s


def to_csv(columns: list[Column], rows: Iterable[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    w.writerow([c.header for c in columns])
    for r in rows:
        w.writerow([_csv_safe(fmt(r.get(c.key), c)) if c.type == "text" else fmt(r.get(c.key), c)
                    for c in columns])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def to_xlsx(columns: list[Column], rows: Iterable[dict], meta: ExportMeta) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "التقرير"
    ws.sheet_view.rightToLeft = True
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4E79")
    for i, c in enumerate(columns, 1):
        cell = ws.cell(row=1, column=i, value=c.header)
        cell.font, cell.fill = head_font, head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = c.width + 2
    ws.freeze_panes = "A2"
    n = 1
    for r in rows:
        n += 1
        for i, c in enumerate(columns, 1):
            v = r.get(c.key)
            cell = ws.cell(row=n, column=i)
            if v is None:
                continue
            if c.type == "int":
                cell.value = int(v)
            elif c.type == "date":
                cell.value, cell.number_format = v, "yyyy-mm-dd"
            elif c.type == "datetime":
                # Excel لا يدعم المناطق الزمنية: يُكتب الوقت المحلي (طرابلس) دون منطقة
                cell.value, cell.number_format = v.astimezone(local_tz()).replace(tzinfo=None), "yyyy-mm-dd hh:mm"
            elif c.type == "bool":
                cell.value = "نعم" if v else "لا"
            else:
                cell.value = _CTRL.sub("", str(v))
                cell.data_type = "s"  # نص دائماً، حتى لو بدأ بـ «=»
    if n > 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{n}"

    info = wb.create_sheet("معلومات التقرير")
    info.sheet_view.rightToLeft = True
    lines = [("الجهة", meta.org), ("التقرير", meta.title),
             ("وقت الإعداد", meta.generated_at.astimezone(local_tz()).strftime("%Y-%m-%d %H:%M") + " (طرابلس)"),
             ("أعدّه", meta.generated_by), ("عدد السجلات", meta.total)]
    lines += [(f"فلتر: {k}", v) for k, v in meta.filters] or [("الفلاتر", "بلا فلاتر")]
    for i, (k, v) in enumerate(lines, 1):
        info.cell(row=i, column=1, value=k).font = Font(bold=True)
        cell = info.cell(row=i, column=2, value=v)
        if isinstance(v, str):
            cell.data_type = "s"
    info.column_dimensions["A"].width, info.column_dimensions["B"].width = 22, 70
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


PDF_CSS = """
@page { size: A4 landscape; margin: 14mm 10mm 14mm 10mm;
  @bottom-center { content: "صفحة " counter(page) " من " counter(pages); font-family: "Noto Naskh Arabic", Amiri,
    "DejaVu Sans", sans-serif; font-size: 8pt; color: #555; }
  @top-left { content: string(title); font-family: "Noto Naskh Arabic", Amiri, "DejaVu Sans", sans-serif;
    font-size: 8pt; color: #555; } }
html { direction: rtl; }
body { font-family: "Noto Naskh Arabic", Amiri, "DejaVu Sans", sans-serif; font-size: 8.5pt; color: #111; }
h1 { font-size: 14pt; margin: 0 0 2mm; string-set: title content(); }
.org { font-size: 9.5pt; color: #333; margin-bottom: 1mm; }
.meta { font-size: 8pt; color: #333; margin-bottom: 3mm; }
.meta span { margin-left: 6mm; }
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
thead { display: table-header-group; }
th { background: #1f4e79; color: #fff; font-weight: bold; padding: 1.2mm; border: 0.3pt solid #1f4e79; }
td { padding: 1mm 1.2mm; border: 0.3pt solid #999; vertical-align: top; overflow-wrap: anywhere; }
tr:nth-child(even) td { background: #f3f6fa; }
td.n { text-align: center; direction: ltr; unicode-bidi: embed; }
.empty { margin-top: 8mm; text-align: center; color: #666; }
"""


def build_report_html(columns: list[Column], rows: Iterable[dict], meta: ExportMeta) -> str:
    total_w = sum(c.width for c in columns)
    cols = "".join(f'<col style="width:{c.width * 100 / total_w:.2f}%">' for c in columns)
    head = "".join(f"<th>{escape(c.header)}</th>" for c in columns)
    body = []
    for r in rows:
        cells = []
        for c in columns:
            cls = ' class="n"' if c.type in ("int", "date", "datetime") else ""
            cells.append(f"<td{cls}>{escape(_CTRL.sub('', fmt(r.get(c.key), c)))}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    filters = " · ".join(f"{escape(k)}: {escape(v)}" for k, v in meta.filters) or "بلا فلاتر"
    when = meta.generated_at.astimezone(local_tz()).strftime("%Y-%m-%d %H:%M")
    table = (f"<table><colgroup>{cols}</colgroup><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"
             if body else '<p class="empty">لا توجد سجلات مطابقة.</p>')
    return f"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><style>{PDF_CSS}</style></head>
<body><div class="org">{escape(meta.org)}</div><h1>{escape(meta.title)}</h1>
<div class="meta"><span>وقت الإعداد: {when} (طرابلس)</span><span>أعدّه: {escape(meta.generated_by)}</span>
<span>عدد السجلات: {meta.total}</span><span>الفلاتر: {filters}</span></div>{table}</body></html>"""


def to_pdf(columns: list[Column], rows: Iterable[dict], meta: ExportMeta) -> bytes:
    from weasyprint import HTML

    from app.services.certificate_pdf import _no_fetch
    return HTML(string=build_report_html(columns, rows, meta), url_fetcher=_no_fetch).write_pdf()
