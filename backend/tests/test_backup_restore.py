"""المرحلة 9: تجربة نسخ احتياطي واستعادة كاملة بالسكربتات الحقيقية في deploy/backup.

تحتاج PostgreSQL (TEST_DATABASE_URL) وأدواته (pg_dump, pg_restore, createdb). تُشغَّل السكربتات بأدوات
GNU، ثم بأدوات busybox إن وُجدت (وهي ما في صورة postgres:16-alpine التي تشغّلها في الإنتاج).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from tests.conftest import BACKEND, PG_URL
from tests.test_certificates import approved_request, configure, issue
from tests.test_imports import post

SCRIPTS = BACKEND.parent / "deploy" / "backup"
pytestmark = pytest.mark.skipif(not PG_URL or not shutil.which("pg_dump"),
                                reason="يحتاج PostgreSQL وأدوات pg_dump")
BUSYBOX_APPLETS = ("sh", "awk", "tar", "gzip", "sha256sum", "find", "date", "du", "cut", "sed", "grep", "mkdir",
                   "rm", "rmdir", "mv", "cp", "cat", "chmod", "chown", "ls", "sort", "tail", "head", "wc", "tr",
                   "id", "dirname", "sleep", "echo", "xargs")


def pg_env(base: dict, url: str) -> dict:
    u = make_url(url)
    env = {**base, "PGHOST": u.host or "localhost", "PGPORT": str(u.port or 5432), "PGUSER": u.username or "",
           "PGDATABASE": u.database}
    if u.password:
        env["PGPASSWORD"] = u.password
    return env


def toolchain(kind: str, tmp: Path) -> dict:
    """بيئة PATH: إما أدوات النظام، وإما busybox + أدوات PostgreSQL فقط (محاكاة صورة alpine)."""
    if kind == "gnu":
        return {"PATH": os.environ["PATH"]}
    bb = shutil.which("busybox")
    if not bb:
        pytest.skip("busybox غير متاح")
    d = tmp / "bin"
    d.mkdir()
    for a in BUSYBOX_APPLETS:
        (d / a).symlink_to(bb)
    for tool in ("pg_dump", "pg_restore", "psql", "createdb", "dropdb"):
        (d / tool).symlink_to(shutil.which(tool))
    (d / "python").symlink_to(shutil.which("python"))
    return {"PATH": str(d)}


def run(script: str, env: dict, *args: str, expect: int = 0, cwd: Path = BACKEND) -> str:
    # يُبحث عن sh في PATH البيئة المعطاة، فيُستعمل busybox sh في محاكاة alpine
    p = subprocess.run(["sh", str(SCRIPTS / script), *args], env=env, cwd=cwd, capture_output=True, text=True,
                       timeout=300)
    out = p.stdout + p.stderr
    assert p.returncode == expect, out
    return out


@pytest.fixture
def populated(db, as_role, db_url):
    """منظومة فيها الجرد الحقيقي المستورد ومستند موثَّق وشهادة صادرة."""
    clerk, reviewer, approver = as_role("registration_clerk"), as_role("document_reviewer"), as_role("approver")
    manager, issuer = as_role("department_manager"), as_role("certificate_issuer")
    assert post(clerk, "").status_code == 201
    configure(manager)
    issue(issuer, approved_request(db, clerk, reviewer, approver, manager))
    return db


@pytest.mark.parametrize("tools", ["gnu", "busybox"])
def test_full_backup_and_restore_trial(populated, tmp_path, tools):
    from app.core.config import get_settings
    from app.services import integrity

    base = {**toolchain(tools, tmp_path), "TZ": "Africa/Tripoli", "LANG": "C.UTF-8"}
    storage = Path(get_settings().storage_dir)
    backups = tmp_path / "backups"
    env = {**pg_env(base, PG_URL), "UPLOADS_DIR": str(storage), "BACKUP_DIR": str(backups)}
    expected = integrity.table_counts(populated)

    out = run("backup.sh", env)
    assert "تمت:" in out
    stamp = (backups / "LAST_SUCCESS").read_text().strip()
    snap = backups / stamp
    assert sorted(p.name for p in snap.iterdir()) == ["SHA256SUMS", "db.dump", "manifest.json", "uploads.tar.gz"]
    assert oct(snap.stat().st_mode & 0o777) == "0o700"
    manifest = json.loads((snap / "manifest.json").read_text())
    assert manifest["alembic_revision"] == integrity.code_head()
    assert manifest["counts"] == expected
    assert manifest["counts"]["companies"] >= 304 and manifest["counts"]["certificates"] == 1
    assert manifest["upload_files"] == len([p for p in storage.rglob("*") if p.is_file()]) >= 2

    # تجربة الاستعادة: قاعدة ومجلد مؤقتان ثم فحص السلامة مقابل manifest، ثم الحذف
    py_env = {**env, "PYTHONPATH": str(BACKEND), "APP_ENV": "test", "SECRET_KEY": "x" * 48}
    out = run("restore-test.sh", py_env)
    assert "النتيجة: سليم" in out and "نجحت تجربة الاستعادة" in out
    assert f"الملفات: {manifest['upload_files']} من {manifest['upload_files']} سليمة" in out
    assert not list(backups.glob(".restore-test-*"))
    left = subprocess.run(["psql", "-Atc", "SELECT count(*) FROM pg_database WHERE datname LIKE 'restore_test_%'"],
                          env=pg_env(os.environ.copy(), PG_URL), capture_output=True, text=True).stdout.strip()
    assert left == "0"


def test_restore_refuses_damaged_backup_and_non_empty_target(populated, tmp_path):
    from app.core.config import get_settings

    base = {"PATH": os.environ["PATH"], "TZ": "Africa/Tripoli"}
    storage = Path(get_settings().storage_dir)
    backups = tmp_path / "backups"
    env = {**pg_env(base, PG_URL), "UPLOADS_DIR": str(storage), "BACKUP_DIR": str(backups)}
    run("backup.sh", env)
    snap = backups / (backups / "LAST_SUCCESS").read_text().strip()

    # الهدف غير فارغ (قاعدة الاختبار نفسها) → رفض دون RESTORE_FORCE، ولا يتغير شيء
    out = run("restore.sh", {**env, "UPLOADS_DIR": str(tmp_path / "x")}, str(snap), expect=1)
    assert "الهدف غير فارغ" in out

    # نسخة معدّلة → رفض قبل لمس أي شيء
    damaged = tmp_path / "damaged"
    shutil.copytree(snap, damaged)
    with (damaged / "uploads.tar.gz").open("r+b") as f:
        f.seek(40)
        f.write(b"\x00\x00\x00")
    out = run("restore.sh", {**env, "PGDATABASE": "postgres", "UPLOADS_DIR": str(tmp_path / "y")}, str(damaged),
              expect=1)
    assert "تالفة أو معدّلة" in out
    assert not (tmp_path / "y").exists() or not any((tmp_path / "y").iterdir())

    # فحص السلامة يكشف ملفاً تلف بعد النسخ في نسخة مستعادة
    keep = {**env, "PYTHONPATH": str(BACKEND), "APP_ENV": "test", "SECRET_KEY": "x" * 48, "KEEP_RESTORE": "yes",
            "TEST_DB": "restore_test_tamper", "TEST_DIR": str(tmp_path / "restored")}
    try:
        run("restore-test.sh", {**keep, "SKIP_CHECK": "yes"}, str(snap))
        victim = next(p for p in (tmp_path / "restored" / "uploads").rglob("*") if p.is_file())
        victim.write_bytes(b"tampered")
        url = make_url(PG_URL).set(database="restore_test_tamper").render_as_string(hide_password=False)
        p = subprocess.run(["python", "-m", "app.cli", "check-integrity", "--manifest",
                            str(tmp_path / "restored" / "manifest.json")], cwd=BACKEND, capture_output=True, text=True,
                           env={**os.environ, "DATABASE_URL": url, "STORAGE_DIR": str(tmp_path / "restored" / "uploads")})
        assert p.returncode == 1, p.stdout + p.stderr
        assert "النتيجة: فشل الفحص" in p.stdout and ("البصمة" in p.stderr or "الحجم" in p.stderr)
    finally:
        subprocess.run(["dropdb", "--if-exists", "restore_test_tamper"], env=pg_env(os.environ.copy(), PG_URL))


def test_retention_keeps_minimum(populated, tmp_path):
    from app.core.config import get_settings

    backups = tmp_path / "backups"
    backups.mkdir()
    for i in range(5):  # نسخ قديمة (أقدم من مدة الاحتفاظ)
        d = backups / f"2025010{i + 1}-020000"
        d.mkdir()
        os.utime(d, (0, 0))
    env = {**pg_env({"PATH": os.environ["PATH"]}, PG_URL), "UPLOADS_DIR": get_settings().storage_dir,
           "BACKUP_DIR": str(backups), "BACKUP_KEEP_DAYS": "14", "BACKUP_KEEP_MIN": "3"}
    run("backup.sh", env)
    kept = sorted(p.name for p in backups.iterdir() if p.is_dir() and not p.name.startswith("."))
    # الجديدة + أحدث نسختين قديمتين = 3؛ والأقدم حُذفت
    assert len(kept) == 3 and "20250105-020000" in kept and "20250101-020000" not in kept


def test_forced_restore_replaces_existing_data(populated, tmp_path):
    from app.core.config import get_settings

    env = {**pg_env({"PATH": os.environ["PATH"], "TZ": "Africa/Tripoli"}, PG_URL),
           "UPLOADS_DIR": get_settings().storage_dir, "BACKUP_DIR": str(tmp_path / "backups")}
    run("backup.sh", env)
    snap = tmp_path / "backups" / (tmp_path / "backups" / "LAST_SUCCESS").read_text().strip()
    target = {**env, "PGDATABASE": "restore_test_force", "UPLOADS_DIR": str(tmp_path / "prod")}
    admin = pg_env(os.environ.copy(), PG_URL)
    subprocess.run(["dropdb", "--if-exists", "restore_test_force"], env=admin, check=True)
    subprocess.run(["createdb", "restore_test_force"], env=admin, check=True)
    try:
        run("restore.sh", target, str(snap))
        # تغيّرت «بيانات الإنتاج» بعد النسخة
        psql = ["psql", "-d", "restore_test_force", "-Atc"]
        subprocess.run([*psql, "INSERT INTO alembic_version VALUES ('later')"], env=admin, check=True)
        assert "الهدف غير فارغ" in run("restore.sh", target, str(snap), expect=1)
        run("restore.sh", {**target, "RESTORE_FORCE": "yes"}, str(snap))
        rev = subprocess.run([*psql, "SELECT string_agg(version_num, ',') FROM alembic_version"], env=admin,
                             capture_output=True, text=True).stdout.strip()
        assert rev == json.loads((snap / "manifest.json").read_text())["alembic_revision"]
        # قيد «للإضافة فقط» على سجل التدقيق مستعاد مع القاعدة
        p = subprocess.run([*psql, "DELETE FROM audit_logs"], env=admin, capture_output=True, text=True)
        assert p.returncode != 0 and "append-only" in p.stderr
        url = make_url(PG_URL).set(database="restore_test_force").render_as_string(hide_password=False)
        p = subprocess.run(["python", "-m", "app.cli", "check-integrity", "--manifest", str(snap / "manifest.json")],
                           cwd=BACKEND, capture_output=True, text=True,
                           env={**os.environ, "DATABASE_URL": url, "STORAGE_DIR": str(tmp_path / "prod")})
        assert p.returncode == 0, p.stdout + p.stderr
    finally:
        subprocess.run(["dropdb", "--if-exists", "restore_test_force"], env=admin)
