"""طلبات التسجيل وسير عملها (وثيقة التحليل §2.3)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UTCDateTime, UUIDPk

REQUEST_STATUSES = ("new", "under_review", "deficient", "complete", "approved", "rejected", "suspended",
                    "certificate_issued")
ACTIVE_STATUSES = ("new", "under_review", "deficient", "complete", "approved", "suspended")
_ACTIVE_SQL = "status IN ('new','under_review','deficient','complete','approved','suspended')"


class RequestSequence(Base):
    """عدّاد أرقام الطلبات لكل سنة؛ يُقفل بـ SELECT … FOR UPDATE فلا يتكرر رقم ولا تظهر فجوة."""
    __tablename__ = "request_sequences"
    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    last_value: Mapped[int] = mapped_column(Integer, default=0)


class RegistrationRequest(UUIDPk, Timestamps, Base):
    __tablename__ = "registration_requests"
    __table_args__ = (
        Index("ix_registration_requests_status_assigned", "status", "assigned_to"),
        # طلب نشط واحد لكل شركة
        Index("uq_registration_requests_active_company", "company_id", unique=True,
              sqlite_where=text(_ACTIVE_SQL), postgresql_where=text(_ACTIVE_SQL)),
        CheckConstraint("status IN ('new','under_review','deficient','complete','approved','rejected',"
                        "'suspended','certificate_issued')", name="status"),
        CheckConstraint("request_type IN ('new','renewal')", name="request_type"),
        CheckConstraint("status <> 'suspended' OR suspended_from IS NOT NULL", name="suspended_from"),
    )
    request_no: Mapped[str] = mapped_column(String(32), unique=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"), index=True)
    request_type: Mapped[str] = mapped_column(String(16), default="new", server_default="new")
    status: Mapped[str] = mapped_column(String(24), default="new", server_default="new")
    suspended_from: Mapped[str | None] = mapped_column(String(24))
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    notes: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    decision_note: Mapped[str | None] = mapped_column(String(2000))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    checklist: Mapped[list[RequestChecklistItem]] = relationship(
        back_populates="request", order_by="RequestChecklistItem.position", lazy="selectin",
        cascade="all, delete-orphan")
    events: Mapped[list[WorkflowEvent]] = relationship(order_by="WorkflowEvent.at", lazy="selectin",
                                                       viewonly=True)
    __mapper_args__ = {"version_id_col": version}


class RequestChecklistItem(UUIDPk, Base):
    __tablename__ = "request_checklist_items"
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("registration_requests.id", ondelete="CASCADE"),
                                                  index=True)
    document_type_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("document_types.id", ondelete="RESTRICT"))
    label: Mapped[str] = mapped_column(String(300))
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # requirement: من متطلبات تصنيف الشركة | custom: أضافه المراجع
    origin: Mapped[str] = mapped_column(String(16), default="custom", server_default="custom")
    position: Mapped[int] = mapped_column(Integer, default=0)
    is_satisfied: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    note: Mapped[str | None] = mapped_column(String(1000))
    checked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    request: Mapped[RegistrationRequest] = relationship(back_populates="checklist")


class WorkflowEvent(UUIDPk, Base):
    """السجل الزمني للطلب. للإضافة فقط (trigger)."""
    __tablename__ = "workflow_events"
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("registration_requests.id", ondelete="RESTRICT"),
                                                  index=True)
    action: Mapped[str] = mapped_column(String(32))
    # create | review | approve | manage | issue — أساس فصل المهام على مستوى الطلب
    duty: Mapped[str] = mapped_column(String(16))
    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str | None] = mapped_column(String(24))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    actor_username: Mapped[str | None] = mapped_column(String(64))
    comment: Mapped[str | None] = mapped_column(String(2000))
    details: Mapped[dict | None] = mapped_column(JSON)
    at: Mapped[datetime] = mapped_column(UTCDateTime)
