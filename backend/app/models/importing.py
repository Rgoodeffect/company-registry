"""دفعات الاستيراد من الجرد (وثيقة التحليل §1.3 و§2.1، المرحلة 8).

كل دفعة تحفظ ملفها المصدر (بصمته) وخياراتها، ولكل سطر من الملف صف في import_rows بنتيجته:
أُنشئت منه شركة، أو تُرك ولماذا. لا يُحذف شيء من هذا: هو أثر الاستيراد ومرجع المطابقة مع الأصل الورقي.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UTCDateTime, UUIDPk

ROW_OUTCOMES = ("imported", "skipped_struck", "skipped_unregistered", "skipped_already_imported", "error")


class ImportBatch(UUIDPk, Base):
    __tablename__ = "import_batches"
    __table_args__ = (Index("ix_import_batches_created", "created_at"),)
    source_document: Mapped[str] = mapped_column(String(300))
    file_name: Mapped[str] = mapped_column(String(300))
    file_sha256: Mapped[str] = mapped_column(String(64))
    review_file_name: Mapped[str | None] = mapped_column(String(300))
    review_file_sha256: Mapped[str | None] = mapped_column(String(64))
    # الخيارات كما اختارها المستخدم: ربط عناوين الأوراق بالتصنيفات، وإدراج قائمة غير المسجلين، وأسبابها الموثقة
    options: Mapped[dict] = mapped_column(JSON)
    counts: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)

    rows: Mapped[list[ImportRow]] = relationship(back_populates="batch", order_by="ImportRow.position")


class ImportRow(UUIDPk, Base):
    __tablename__ = "import_rows"
    __table_args__ = (
        CheckConstraint("outcome IN ('imported','skipped_struck','skipped_unregistered',"
                        "'skipped_already_imported','error')", name="outcome"),
        Index("ix_import_rows_batch", "batch_id", "position"),
        Index("ix_import_rows_company", "company_id"),
        # السطر الواحد من المصدر لا يُنشئ أكثر من شركة واحدة، ولو تكرر الاستيراد أو تزامن
        Index("uq_import_rows_imported_once", "source_document", "source_key", unique=True,
              sqlite_where=text("outcome = 'imported'"), postgresql_where=text("outcome = 'imported'")),
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("import_batches.id", ondelete="RESTRICT"))
    position: Mapped[int] = mapped_column(Integer)
    source_document: Mapped[str] = mapped_column(String(300))
    source_key: Mapped[str] = mapped_column(String(50))
    source_page: Mapped[int | None] = mapped_column(Integer)
    list_type: Mapped[str | None] = mapped_column(String(40))
    sheet_heading: Mapped[str | None] = mapped_column(String(200))
    name_as_source: Mapped[str | None] = mapped_column(String(300))
    outcome: Mapped[str] = mapped_column(String(32))
    message: Mapped[str | None] = mapped_column(String(1000))
    raw: Mapped[dict] = mapped_column(JSON)
    review: Mapped[dict | None] = mapped_column(JSON)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"))

    batch: Mapped[ImportBatch] = relationship(back_populates="rows")
