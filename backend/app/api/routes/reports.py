"""لوحة التحكم، والبحث السريع الموحد، والتقارير وتصديرها (CSV / Excel / PDF)."""
from __future__ import annotations

import re
import uuid
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.deps import current_user, request_ctx, require
from app.core.config import get_settings
from app.core.time import local_tz, today_local, utcnow
from app.db.session import get_db
from app.models import Category, Company, DocumentType, User
from app.services import alerts, audit, exporters
from app.services import reports as svc

router = APIRouter(tags=["التقارير ولوحة التحكم"])

MEDIA = {"csv": "text/csv; charset=utf-8",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         "pdf": "application/pdf"}
PREVIEW_ROWS = 200


@router.get("/dashboard")
def get_dashboard(db: Session = Depends(get_db), user: User = Depends(require("reports.view"))):
    """المؤشرات بحسب صلاحيات المستخدم: كل قسم يظهر لمن يملك صلاحية عرض مجاله."""
    data = svc.dashboard(db, today_local(), user.permission_codes)
    run = alerts.last_run(db)
    data["alerts_last_run"] = None if run is None else {
        "run_date": run.run_date, "status": run.status, "trigger": run.trigger, "finished_at": run.finished_at,
        "created_count": run.created_count}
    return data


@router.get("/search")
def quick_search(request: Request, q: str = Query(..., min_length=2, max_length=200),
                 limit: int = Query(5, ge=1, le=20), db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    result = svc.quick_search(db, q, user.permission_codes, limit)
    audit.record(db, "search.quick", actor=user, details={"q": q, "totals": {k: v["total"] for k, v in result.items()}},
                 ctx=request_ctx(request))
    db.commit()
    return {"q": q, "results": result}


def _allowed(report: svc.Report, user: User) -> bool:
    return report.permission in user.permission_codes


@router.get("/reports")
def list_reports(user: User = Depends(require("reports.view"))):
    """التقارير المتاحة لك، بأعمدتها وفلاترها (للواجهة)."""
    out = []
    for r in svc.REPORTS.values():
        if not _allowed(r, user):
            continue
        schema = r.filters.model_json_schema()
        out.append({"name": r.name, "title": r.title, "description": r.description,
                    "columns": [{"key": c.key, "header": c.header, "type": c.type} for c in r.columns],
                    "filters": [{"name": k, "label": svc.FILTER_LABELS_AR.get(k, k), "schema": v}
                                for k, v in schema.get("properties", {}).items()],
                    "can_export": "reports.export" in user.permission_codes})
    return out


def _filter_labels(db: Session, report: str, f) -> list[tuple[str, str]]:
    """الفلاتر المستعملة بصيغة مقروءة (الأسماء بدل المعرّفات) لتُطبع في التقرير."""
    names = {"category_id": (Category, "name_ar"), "document_type_id": (DocumentType, "name_ar"),
             "company_id": (Company, "legal_name")}
    out = []
    for k, v in f.model_dump(exclude_none=True).items():
        if v == type(f).model_fields[k].default:
            continue
        if k in names and isinstance(v, uuid.UUID):
            model, attr = names[k]
            obj = db.get(model, v)
            v = getattr(obj, attr) if obj is not None else str(v)
        elif isinstance(v, bool):
            v = "نعم" if v else "لا"
        elif isinstance(v, date):
            v = v.isoformat()
        else:
            v = svc.value_label(report, k, v)
        out.append((svc.FILTER_LABELS_AR.get(k, k), str(v)))
    return out


def _ascii_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)


@router.get("/reports/{name}")
def run_report(name: str, request: Request, format: str = Query("json", pattern="^(json|csv|xlsx|pdf)$"),
               db: Session = Depends(get_db), user: User = Depends(require("reports.view"))):
    """format=json معاينة (أول 200 سجل)؛ csv/xlsx/pdf تصدير كامل يتطلب reports.export ويُسجَّل في التدقيق.
    الفلاتر تُمرَّر معاملات استعلام بأسمائها (انظر GET /api/reports)."""
    report = svc.REPORTS.get(name)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التقرير غير موجود")
    if not _allowed(report, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "لا تملك صلاحية عرض بيانات هذا التقرير")
    if format != "json" and "reports.export" not in user.permission_codes:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "لا تملك صلاحية تصدير التقارير")
    params = {k: v for k, v in request.query_params.multi_items() if k != "format"}
    try:
        filters = report.filters.model_validate(params)
    except ValidationError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            [{"field": ".".join(map(str, x["loc"])), "message": x["msg"]} for x in e.errors()]) from None
    if name == "expiring" and "certificates.view" not in user.permission_codes:
        if filters.kind == "certificates":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "لا تملك صلاحية عرض الشهادات")
        filters.kind = "documents"

    s = get_settings()
    limit = {"json": PREVIEW_ROWS, "csv": s.export_max_rows, "xlsx": s.export_max_rows,
             "pdf": s.export_pdf_max_rows}[format]
    today = today_local()
    total, rows = report.fetch(db, filters, today, limit if format == "json" else limit + 1)
    if format == "json":
        return {"name": name, "title": report.title, "today": today, "total": total,
                "columns": [{"key": c.key, "header": c.header, "type": c.type} for c in report.columns],
                "rows": list(rows), "truncated": total > PREVIEW_ROWS}
    if total > limit:
        audit.record(db, "report.export", actor=user, outcome="failure", entity_type="report", entity_id=name,
                     details={"format": format, "total": total, "limit": limit, "reason": "too_many_rows"},
                     ctx=request_ctx(request))
        db.commit()
        hint = "؛ استعمل CSV أو Excel" if format == "pdf" else ""
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"عدد السجلات ({total}) يتجاوز الحد المسموح لهذه الصيغة ({limit}). "
                            f"ضيّق الفلاتر{hint}.")

    now = utcnow()
    meta = exporters.ExportMeta(title=report.title, generated_at=now,
                                generated_by=f"{user.full_name} ({user.username})",
                                filters=_filter_labels(db, name, filters), total=total)
    rows = list(rows)
    if format == "csv":
        data = exporters.to_csv(report.columns, rows)
    elif format == "xlsx":
        data = exporters.to_xlsx(report.columns, rows, meta)
    else:
        data = exporters.to_pdf(report.columns, rows, meta)
    audit.record(db, "report.export", actor=user, entity_type="report", entity_id=name,
                 details={"format": format, "rows": len(rows),
                          "filters": filters.model_dump(mode="json", exclude_none=True)},
                 ctx=request_ctx(request))
    db.commit()
    stamp = now.astimezone(local_tz()).strftime("%Y%m%d-%H%M")
    ar_name = f"{report.title}-{stamp}.{format}"
    return Response(content=data, media_type=MEDIA[format], headers={
        "Content-Disposition": f"attachment; filename=\"{_ascii_name(f'{name}-{stamp}.{format}')}\"; "
                               f"filename*=UTF-8''{quote(ar_name)}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
        "X-Report-Rows": str(len(rows)),
    })
