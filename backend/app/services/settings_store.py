from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import SystemSetting
from app.rbac.matrix import DEFAULT_SETTINGS


def get_value(db: Session, key: str):
    s = db.get(SystemSetting, key)
    return s.value if s is not None else DEFAULT_SETTINGS[key]["value"]


def expiring_window_days(db: Session) -> int:
    """«ينتهي قريباً» = داخل أكبر عتبة تنبيه مضبوطة."""
    th = get_value(db, "alerts.thresholds_days") or [90]
    return max(th)
