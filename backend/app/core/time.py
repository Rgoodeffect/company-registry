from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.core.config import get_settings


def utcnow() -> datetime:
    return datetime.now(UTC)


def local_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def today_local():
    """تاريخ اليوم بتوقيت طرابلس — يُستخدم لحساب الصلاحيات لاحقاً."""
    return datetime.now(local_tz()).date()
