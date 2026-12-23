"""فحص سلامة المنظومة: بعد الاستعادة من نسخة احتياطية، أو دورياً في الإنتاج.

يتحقق من:
- أن قاعدة البيانات على آخر migration يعرفها الكود.
- سلامة سلسلة بصمات سجل التدقيق.
- أن ملف كل إصدار مستند وكل شهادة موجود في التخزين وبصمته (SHA-256) وحجمه كما سُجّلا.
- أعداد الجداول الأساسية، ومطابقتها لملف manifest.json الذي تكتبه أداة النسخ الاحتياطي.
- الملفات الموجودة في التخزين دون سجل يشير إليها (تحذير فقط).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Certificate, DocumentVersion
from app.services import audit
from app.storage import get_storage

BACKEND = Path(__file__).resolve().parents[2]
# الجداول التي تُعدّ في النسخة الاحتياطية وفي الفحص؛ يجب أن تطابق قائمة deploy/backup/backup.sh
COUNTED_TABLES = ("users", "companies", "company_phones", "duplicate_candidates", "company_documents",
                  "document_versions", "registration_requests", "workflow_events", "certificates",
                  "certificate_events", "notifications", "import_batches", "import_rows", "audit_logs")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    info: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings, **self.info}


def code_head() -> str:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def table_counts(db: Session) -> dict[str, int]:
    return {t: db.scalar(text(f"SELECT COUNT(*) FROM {t}")) for t in COUNTED_TABLES}  # noqa: S608 (أسماء ثابتة)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check(db: Session, *, manifest: dict | None = None, check_files: bool = True, limit_errors: int = 50) -> Report:
    r = Report()

    def err(msg: str) -> None:
        if len(r.errors) < limit_errors:
            r.errors.append(msg)
        elif len(r.errors) == limit_errors:
            r.errors.append("… أخطاء أخرى لم تُعرض")

    current = db.scalar(text("SELECT version_num FROM alembic_version"))
    head = code_head()
    r.info["db_revision"], r.info["code_revision"] = current, head
    if current != head:
        err(f"قاعدة البيانات على الـmigration {current} والكود على {head}")

    chain = audit.verify_chain(db)
    r.info["audit_chain"] = chain
    if not chain["ok"]:
        err(f"سلسلة سجل التدقيق مكسورة عند القيد {chain['broken_at_id']} ({chain['reason']})")

    counts = table_counts(db)
    r.info["counts"] = counts
    if manifest:
        if manifest.get("alembic_revision") and manifest["alembic_revision"] != current:
            err(f"الـmigration في النسخة {manifest['alembic_revision']} يختلف عن المستعاد {current}")
        for t, n in (manifest.get("counts") or {}).items():
            if t in counts and counts[t] != n:
                err(f"عدد سجلات {t}: في النسخة {n} وبعد الاستعادة {counts[t]}")

    if check_files:
        storage = get_storage()
        referenced: set[str] = set()
        files = [("إصدار مستند", v.storage_key, v.sha256, v.size_bytes, v.id)
                 for v in db.scalars(select(DocumentVersion))]
        files += [("شهادة", c.pdf_storage_key, c.pdf_sha256, c.pdf_size_bytes, c.serial_no)
                  for c in db.scalars(select(Certificate))]
        checked = 0
        for kind, key, sha, size, ref in files:
            referenced.add(key)
            try:
                path = storage._path(key)
            except ValueError:
                err(f"{kind} {ref}: مفتاح تخزين غير صالح")
                continue
            if not path.is_file():
                err(f"{kind} {ref}: الملف غير موجود في التخزين")
                continue
            if path.stat().st_size != size:
                err(f"{kind} {ref}: الحجم {path.stat().st_size} والمسجل {size}")
                continue
            if _sha256_file(path) != sha:
                err(f"{kind} {ref}: البصمة لا تطابق المسجلة (الملف معدَّل أو تالف)")
                continue
            checked += 1
        r.info["files_checked"] = checked
        r.info["files_referenced"] = len(files)
        root = storage.root
        if root.is_dir():
            on_disk = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}
            orphans = on_disk - referenced
            r.info["files_unreferenced"] = len(orphans)
            if orphans:
                r.warnings.append(f"{len(orphans)} ملفاً في التخزين دون سجل يشير إليه (لا تُحذف تلقائياً)")
        elif files:
            err(f"مجلد التخزين غير موجود: {root}")
    return r


def load_manifest(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))



