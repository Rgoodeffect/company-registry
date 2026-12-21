from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from app.db.base import Base, include_object
from tests.conftest import alembic_cfg


def test_models_match_migrations(db_url):
    eng = create_engine(db_url)
    with eng.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"include_object": include_object}), Base.metadata)
    eng.dispose()
    assert diff == []


def test_downgrade_and_upgrade_roundtrip(db_url):
    cfg = alembic_cfg(db_url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
