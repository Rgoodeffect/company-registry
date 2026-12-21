"""بيئة الاختبار: قاعدة بيانات جديدة لكل اختبار عبر migrations الحقيقية.

افتراضياً SQLite. لتشغيلها على PostgreSQL:
    TEST_DATABASE_URL=postgresql+psycopg://user:pass@host/db pytest
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

BACKEND = Path(__file__).resolve().parents[1]
PG_URL = os.environ.get("TEST_DATABASE_URL")
_TMP = Path(tempfile.mkdtemp(prefix="regtest-"))
_TEMPLATE = _TMP / "template.db"

os.environ.update({"APP_ENV": "test", "COOKIE_SECURE": "false",
                   "SECRET_KEY": "test-secret-key-for-unit-tests-only-0123456789"})

from app.core.config import get_settings  # noqa: E402
from app.core.security import CSRF_COOKIE, hash_password  # noqa: E402
from app.db import session as db_session  # noqa: E402
from app.models import Role, User  # noqa: E402
from app.rbac.matrix import ROLES  # noqa: E402
from app.rbac.sync import sync_rbac  # noqa: E402

PASSWORD = "Str0ng-Passw0rd!"


def alembic_cfg(url: str) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _fresh_database(tmp_path: Path) -> str:
    if PG_URL:
        eng = create_engine(PG_URL)
        with eng.begin() as c:
            c.execute(text("DROP SCHEMA public CASCADE"))
            c.execute(text("CREATE SCHEMA public"))
        eng.dispose()
        command.upgrade(alembic_cfg(PG_URL), "head")
        return PG_URL
    if not _TEMPLATE.exists():
        command.upgrade(alembic_cfg(f"sqlite:///{_TEMPLATE}"), "head")
    db_file = tmp_path / "test.db"
    shutil.copy(_TEMPLATE, db_file)
    return f"sqlite:///{db_file}"


@pytest.fixture
def db_url(tmp_path, monkeypatch) -> str:
    url = _fresh_database(tmp_path)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "uploads"))
    monkeypatch.delenv("CLAMAV_HOST", raising=False)
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://registry.test")
    get_settings.cache_clear()
    db_session.reset_engine()
    with db_session.new_session() as db:
        sync_rbac(db)
    yield url
    db_session.reset_engine()
    get_settings.cache_clear()


@pytest.fixture
def db(db_url):
    s = db_session.new_session()
    yield s
    s.close()


@pytest.fixture
def make_user(db):
    def _make(username: str, roles: list[str], *, must_change: bool = False, active: bool = True,
              password: str = PASSWORD) -> User:
        role_objs = [db.query(Role).filter_by(code=c).one() for c in roles]
        u = User(username=username, full_name=f"مستخدم {username}", email=f"{username}@example.ly",
                 password_hash=hash_password(password), must_change_password=must_change,
                 is_active=active, roles=role_objs)
        db.add(u)
        db.commit()
        return u
    return _make


@pytest.fixture
def users(make_user) -> dict[str, User]:
    """مستخدم واحد لكل دور، باسم الدور نفسه (مع استبدال _ بـ -)."""
    return {code: make_user(code.replace("_", "-"), [code]) for code in ROLES}


@pytest.fixture
def app(db_url):
    from app.main import create_app
    return create_app()


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def login(client: TestClient, username: str, password: str = PASSWORD, expect: int = 200):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == expect, r.text
    if r.status_code == 200:
        client.headers["X-CSRF-Token"] = client.cookies.get(CSRF_COOKIE)
    return r


@pytest.fixture
def as_role(app, users):
    """يعيد عميلاً مسجلاً دخوله بالدور المطلوب."""
    clients = []

    def _as(role: str) -> TestClient:
        c = TestClient(app)
        clients.append(c)
        login(c, role.replace("_", "-"))
        return c
    yield _as
    for c in clients:
        c.close()
