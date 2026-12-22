"""يهيئ قاعدة بيانات اختبار الواجهة: الترحيلات، الأدوار، ومستخدم لكل دور بكلمة مرور معروفة.

    python e2e/seed.py   (مع DATABASE_URL يشير إلى قاعدة اختبار فارغة)
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import new_session  # noqa: E402
from app.models import Role, User  # noqa: E402
from app.rbac.matrix import ROLES  # noqa: E402
from app.rbac.sync import sync_rbac  # noqa: E402

PASSWORD = "E2e-Passw0rd!x"

cfg = Config(str(BACKEND / "alembic.ini"))
cfg.set_main_option("script_location", str(BACKEND / "alembic"))
cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
command.upgrade(cfg, "head")
with new_session() as db:
    sync_rbac(db)
    for code in ROLES:
        name = code.replace("_", "-")
        if db.query(User).filter_by(username=name).first():
            continue
        db.add(User(username=name, full_name=f"{ROLES[code]['name_ar']} (اختبار)", email=f"{name}@example.ly",
                    password_hash=hash_password(PASSWORD), must_change_password=False,
                    roles=[db.query(Role).filter_by(code=code).one()]))
    db.add(User(username="new-clerk", full_name="موظف جديد", email="new-clerk@example.ly",
                password_hash=hash_password(PASSWORD), must_change_password=True,
                roles=[db.query(Role).filter_by(code="registration_clerk").one()]))
    db.commit()
print("seeded")
