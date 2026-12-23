"""المرحلة 9: فحص السلامة المستعمل بعد الاستعادة ودورياً."""
import json

import pytest
from sqlalchemy import select

from app import cli
from app.models import Certificate, DocumentVersion
from app.services import integrity
from app.storage import get_storage
from tests.test_certificates import approved_request, configure, issue


@pytest.fixture
def populated(db, as_role):
    clerk, reviewer, approver = as_role("registration_clerk"), as_role("document_reviewer"), as_role("approver")
    manager, issuer = as_role("department_manager"), as_role("certificate_issuer")
    configure(manager)
    req = approved_request(db, clerk, reviewer, approver, manager)
    issue(issuer, req)
    db.expire_all()
    return db


def test_healthy_system_passes(populated):
    r = integrity.check(populated)
    assert r.ok, r.errors
    assert r.info["db_revision"] == r.info["code_revision"] == integrity.code_head()
    assert r.info["audit_chain"]["ok"] is True
    assert r.info["files_checked"] == r.info["files_referenced"] >= 2  # مستند وشهادة على الأقل
    assert r.info["counts"]["certificates"] == 1


def test_tampered_missing_and_orphan_files(populated):
    db = populated
    storage = get_storage()
    version = db.scalar(select(DocumentVersion))
    cert = db.scalar(select(Certificate))
    storage._path(version.storage_key).write_bytes(b"%PDF-1.4 altered")
    storage._path(cert.pdf_storage_key).unlink()
    storage.put(b"stray file")
    r = integrity.check(db)
    assert not r.ok
    joined = "\n".join(r.errors)
    assert "إصدار مستند" in joined and ("البصمة" in joined or "الحجم" in joined)
    assert f"شهادة {cert.serial_no}: الملف غير موجود" in joined
    assert r.info["files_unreferenced"] == 1 and r.warnings


def test_manifest_mismatch_is_reported(populated):
    counts = integrity.table_counts(populated)
    good = {"alembic_revision": integrity.code_head(), "counts": counts}
    assert integrity.check(populated, manifest=good).ok
    bad = {"alembic_revision": "0001", "counts": {**counts, "companies": counts["companies"] + 1}}
    r = integrity.check(populated, manifest=bad, check_files=False)
    assert any("0001" in e for e in r.errors)
    assert any("companies" in e for e in r.errors)


def test_cli_exit_codes_and_audit(populated, tmp_path, capsys):
    m = tmp_path / "manifest.json"
    m.write_text(json.dumps({"alembic_revision": integrity.code_head(),
                             "counts": integrity.table_counts(populated)}), encoding="utf-8")
    assert cli.main(["check-integrity", "--manifest", str(m)]) == 0
    assert "النتيجة: سليم" in capsys.readouterr().out
    # الفحص يُسجَّل في التدقيق ولا يكسر السلسلة، فيبقى الفحص التالي سليماً
    assert cli.main(["check-integrity", "--json", "--no-files"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["audit_chain"]["ok"] is True
    m.write_text(json.dumps({"counts": {"users": 9999}}), encoding="utf-8")
    assert cli.main(["check-integrity", "--manifest", str(m), "--no-files"]) == 1
