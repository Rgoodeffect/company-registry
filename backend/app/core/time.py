from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.core.config import get_settings


def utcnow() -> datetime:
    return datetime.now(UTC)


def local_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def today_local(now: datetime | None = None):
    """تاريخ اليوم بتوقيت طرابلس، أساس حساب حالات المستندات والصلاحيات."""
    return (now or datetime.now(UTC)).astimezone(local_tz()).date()
