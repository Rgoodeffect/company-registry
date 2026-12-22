from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, request_ctx
from app.api.schemas import SettingIn, SettingOut
from app.db.session import get_db
from app.models import SystemSetting, User
from app.services import audit
from app.services.certificates import validate_serial_format

router = APIRouter(prefix="/settings", tags=["الإعدادات"])
# إعدادات قرارها إداري: تغييرها يتطلب سبباً موثقاً (رقم القرار مثلاً) يُحفظ في سجل التدقيق
REASON_REQUIRED = {"workflow.enforce_separation_of_duties", "certificate.validity_months",
                   "certificate.serial_format", "certificate.statement_ar", "certificate.verification_scope"}


def _validate(key: str, value):
    """يعيد القيمة بعد التحقق أو يرفع ValueError برسالة عربية."""
    if key == "certificate.validity_months":
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 120):
            raise ValueError("مدة الصلاحية عدد صحيح من 1 إلى 120 شهراً، أو فارغة")
    elif key == "certificate.serial_format":
        if value is not None:
            validate_serial_format(value)
    elif key == "certificate.statement_ar":
        if value is not None and (not isinstance(value, str) or len(value.strip()) > 1000):
            raise ValueError("النص لا يتجاوز 1000 حرف، أو فارغ")
        value = value.strip() or None if isinstance(value, str) else value
    elif key == "certificate.verification_scope":
        if value not in ("authenticated", "anonymous"):
            raise ValueError("القيمة authenticated أو anonymous")
    elif key == "alerts.thresholds_days":
        if (not isinstance(value, list) or not value or len(value) > 10
                or any(not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 365 for v in value)
                or len(set(value)) != len(value)):
            raise ValueError("قائمة أيام فريدة بين 1 و365")
        value = sorted(value, reverse=True)
    elif key == "alerts.recipient_roles":
        from app.models.notification import NOTIFICATION_KINDS
        from app.rbac.matrix import ROLES
        if (not isinstance(value, dict) or set(value) != set(NOTIFICATION_KINDS)
                or any(not isinstance(v, list) or any(r not in ROLES for r in v) or len(set(v)) != len(v)
                       for v in value.values())):
            raise ValueError("كائن بالمفتاحين document_expiry وcertificate_expiry، وقيمة كل منهما قائمة "
                             "رموز أدوار موجودة دون تكرار")
    elif key == "workflow.enforce_separation_of_duties":
        if not isinstance(value, bool):
            raise ValueError("القيمة true أو false")
    elif key == "uploads.max_size_mb":
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 100:
            raise ValueError("الحجم عدد صحيح من 1 إلى 100")
    else:
        raise ValueError("إعداد غير معروف")
    return value


@router.get("", response_model=list[SettingOut])
def list_settings(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return list(db.scalars(select(SystemSetting).order_by(SystemSetting.key)))


@router.put("/{key}", response_model=SettingOut)
def update_setting(key: str, body: SettingIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    setting = db.get(SystemSetting, key)
    if setting is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الإعداد غير موجود")
    if f"settings.{setting.scope}" not in user.permission_codes:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "لا تملك صلاحية تنفيذ هذا الإجراء")
    try:
        value = _validate(key, body.value)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    before = setting.value
    if key in REASON_REQUIRED and value != before and len((body.reason or "").strip()) < 10:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "تغيير هذا الإعداد يتطلب سبباً موثقاً (10 أحرف على الأقل)، مثل رقم القرار الإداري")
    setting.value = value
    setting.updated_by = user.id
    audit.record(db, "setting.update", actor=user, entity_type="system_setting", entity_id=key,
                 details={"before": before, "after": value, **({"reason": body.reason} if body.reason else {})}, ctx=request_ctx(request))
    db.commit()
    db.refresh(setting)
    return setting
