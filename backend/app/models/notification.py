"""التنبيهات (وثيقة التحليل §2.1، المرحلة 6).

تنبيه واحد لكل (مستخدم، نوع، كيان، عتبة، تاريخ انتهاء): القيد الفريد يمنع التكرار حتى لو شُغّلت المهمة
أكثر من مرة في اليوم أو بالتوازي. تاريخ الانتهاء جزء من المفتاح: إن جُدّد المستند (تغيّر تاريخ انتهائه)
تبدأ دورة تنبيهات جديدة له، ويُغلق ما سبقها.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UTCDateTime, UUIDPk

NOTIFICATION_KINDS = ("document_expiry", "certificate_expiry")
CLOSE_REASONS = ("superseded", "renewed", "not_applicable")


class AlertRun(UUIDPk, Base):
    """سجل تشغيل مهمة التنبيهات اليومية."""
    __tablename__ = "alert_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running','succeeded','failed')", name="status"),
        CheckConstraint("trigger IN ('scheduled','manual')", name="trigger"),
        Index("ix_alert_runs_run_date", "run_date"),
    )
    run_date: Mapped[date] = mapped_column(Date)
    trigger: Mapped[str] = mapped_column(String(16))
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(16), default="running")
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    thresholds: Mapped[str | None] = mapped_column(String(100))
    scanned_documents: Mapped[int] = mapped_column(Integer, default=0)
    scanned_certificates: Mapped[int] = mapped_column(Integer, default=0)
    created_count: Mapped[int] = mapped_column(Integer, default=0)
    closed_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(1000))


class Notification(UUIDPk, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", "entity_id", "threshold_days", "due_date", name="uq_notifications_once"),
        CheckConstraint("kind IN ('document_expiry','certificate_expiry')", name="kind"),
        CheckConstraint("threshold_days >= 0", name="threshold"),
        CheckConstraint("closed_reason IS NULL OR closed_reason IN ('superseded','renewed','not_applicable')",
                        name="closed_reason"),
        Index("ix_notifications_user_open", "user_id", "closed_at", "read_at"),
        Index("ix_notifications_entity", "entity_id"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"))
    # 0 = انتهى فعلاً؛ غير ذلك = أصغر عتبة (بالأيام) بلغها الكيان
    threshold_days: Mapped[int] = mapped_column(Integer)
    due_date: Mapped[date] = mapped_column(Date)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(String(1000))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("alert_runs.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # يُغلق التنبيه حين تحل محله عتبة أقرب، أو يُجدَّد الكيان، أو لم يعد ينطبق (حُذف/أُلغيت الشهادة)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    closed_reason: Mapped[str | None] = mapped_column(String(16))
