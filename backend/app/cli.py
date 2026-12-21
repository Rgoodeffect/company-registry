"""أوامر الإدارة:
  python -m app.cli seed-rbac                     مزامنة الأدوار والصلاحيات والإعدادات الافتراضية
  python -m app.cli create-admin USERNAME "الاسم" EMAIL   (كلمة المرور من ADMIN_PASSWORD أو تُطلب)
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


def main(argv: list[str]) -> int:
    if argv[:1] == ["seed-rbac"]:
        seed_rbac()
        return 0
    if argv[:1] == ["create-admin"] and len(argv) == 4:
        return create_admin(*argv[1:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
