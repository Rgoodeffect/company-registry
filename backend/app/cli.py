"""أوامر الإدارة:
  python -m app.cli seed-rbac                     مزامنة الأدوار والصلاحيات والإعدادات الافتراضية
  python -m app.cli create-admin USERNAME "الاسم" EMAIL   (كلمة المرور من ADMIN_PASSWORD أو تُطلب)
  python -m app.cli check-integrity [--manifest manifest.json] [--no-files] [--json]
        فحص السلامة: الـmigration، وسلسلة التدقيق، وبصمات الملفات، والأعداد مقارنة بالنسخة الاحتياطية
"""
from __future__ import annotations

import getpass
import os
import sys

from sqlalchemy import func, select

from app.core.security import hash_password, password_policy_errors
from app.db.session import new_session
from app.models import Role, User
from app.rbac.sync import sync_rbac
from app.services import audit


def seed_rbac() -> None:
    with new_session() as db:
        sync_rbac(db)
    print("تمت مزامنة الأدوار والصلاحيات والإعدادات")


def create_admin(username: str, full_name: str, email: str) -> int:
    password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("كلمة المرور المؤقتة: ")
    errors = password_policy_errors(password, username)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    with new_session() as db:
        sync_rbac(db)
        if db.scalar(select(User.id).where(func.lower(User.username) == username.lower())):
            print("اسم المستخدم موجود مسبقاً", file=sys.stderr)
            return 1
        role = db.scalar(select(Role).where(Role.code == "system_admin"))
        user = User(username=username.lower(), full_name=full_name, email=email.lower(),
                    password_hash=hash_password(password), must_change_password=True, roles=[role])
        db.add(user)
        db.flush()
        audit.record(db, "user.create", entity_type="user", entity_id=user.id, actor_username="cli",
                     details={"after": {"username": user.username, "roles": ["system_admin"]}, "via": "cli"})
        db.commit()
    print(f"أُنشئ مدير النظام {username}. سيُطلب تغيير كلمة المرور عند أول دخول.")
    return 0


def check_integrity(args: list[str]) -> int:
    import argparse
    import json

    from app.services import integrity
    p = argparse.ArgumentParser(prog="check-integrity")
    p.add_argument("--manifest")
    p.add_argument("--no-files", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(args)
    manifest = integrity.load_manifest(a.manifest) if a.manifest else None
    with new_session() as db:
        report = integrity.check(db, manifest=manifest, check_files=not a.no_files)
        # الفحص نفسه يُسجَّل في التدقيق (بعد التحقق من السلسلة، فلا يؤثر في نتيجته)
        audit.record(db, "integrity.check", actor_username="cli", entity_type="system",
                     details={"ok": report.ok, "errors": report.errors[:10], "warnings": report.warnings,
                              "counts": report.info.get("counts"), "manifest": a.manifest},
                     outcome="success" if report.ok else "failure")
        db.commit()
    if a.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2, default=str))
    else:
        i = report.info
        print(f"الـmigration: {i['db_revision']} (الكود: {i['code_revision']})")
        print(f"سجل التدقيق: {i['audit_chain']['checked']} قيداً، {'سليم' if i['audit_chain']['ok'] else 'مكسور'}")
        if "files_referenced" in i:
            print(f"الملفات: {i['files_checked']} من {i['files_referenced']} سليمة")
        for t, n in i["counts"].items():
            print(f"  {t}: {n}")
        for w in report.warnings:
            print(f"تحذير: {w}")
        for e in report.errors:
            print(f"خطأ: {e}", file=sys.stderr)
        print("النتيجة: سليم" if report.ok else "النتيجة: فشل الفحص")
    return 0 if report.ok else 1


def main(argv: list[str]) -> int:
    if argv[:1] == ["check-integrity"]:
        return check_integrity(argv[1:])
    if argv[:1] == ["seed-rbac"]:
        seed_rbac()
        return 0
    if argv[:1] == ["create-admin"] and len(argv) == 4:
        return create_admin(*argv[1:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
