import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.models import AuditLog


def test_certificate_validity_is_unset_by_default(as_role, users):
    c = as_role("registration_clerk")
    settings = {s["key"]: s for s in c.get("/api/settings").json()}
    assert settings["certificate.validity_months"]["value"] is None
    assert settings["certificate.serial_format"]["value"] is None
    assert settings["alerts.thresholds_days"]["value"] == [90, 60, 30, 15, 7]


def test_manager_sets_business_setting_with_validation_and_audit(as_role, users, db):
    m = as_role("department_manager")
    for bad in (0, 121, "12", 1.5, True):
        assert m.put("/api/settings/certificate.validity_months", json={"value": bad}).status_code == 422
    # قرار إداري: لا يُقبل التغيير دون سبب موثق
    assert m.put("/api/settings/certificate.validity_months", json={"value": 12}).status_code == 422
    r = m.put("/api/settings/certificate.validity_months", json={"value": 12, "reason": "قرار المدير رقم 5/2026"})
    assert r.status_code == 200 and r.json()["value"] == 12
    entry = db.query(AuditLog).filter_by(action="setting.update").one()
    assert entry.details == {"before": None, "after": 12, "reason": "قرار المدير رقم 5/2026"}
    r = m.put("/api/settings/alerts.thresholds_days", json={"value": [7, 30, 90]})
    assert r.json()["value"] == [90, 30, 7]
    assert m.put("/api/settings/alerts.thresholds_days", json={"value": [7, 7]}).status_code == 422
    reason = "قرار المدير رقم 5/2026"
    assert m.put("/api/settings/certificate.serial_format",
                 json={"value": "LJOC-{year}-{seq:06d}", "reason": reason}).status_code == 200
    for bad in ("no placeholder", "{seq}{seq}", "A-{seq.__class__}", "A-{seq:6d}", "A {seq}", "{year}{year}{seq}",
                "A-{seq:013d}", "x" * 65 + "{seq}", 5):
        assert m.put("/api/settings/certificate.serial_format",
                     json={"value": bad, "reason": reason}).status_code == 422, bad
    for scope_value, code in (("anonymous", 200), ("public", 422), ("authenticated", 200)):
        assert m.put("/api/settings/certificate.verification_scope",
                     json={"value": scope_value, "reason": reason}).status_code == code
    assert m.put("/api/settings/unknown.key", json={"value": 1}).status_code == 404


@pytest.mark.parametrize("overrides", [
    {},  # السر الافتراضي
    {"secret_key": "short"},
    {"secret_key": "x" * 40, "cookie_secure": False, "database_url": "postgresql+psycopg://u:p@h/d"},
    {"secret_key": "x" * 40, "database_url": "sqlite:///prod.db"},
])
def test_production_guards(overrides, monkeypatch):
    for k in ("SECRET_KEY", "COOKIE_SECURE", "DATABASE_URL"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="production", **overrides)


def test_production_valid_config(monkeypatch):
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    s = Settings(_env_file=None, app_env="production", secret_key="x" * 40,
                 database_url="postgresql+psycopg://u:p@h/d", clamav_host="clamav")
    assert s.cookie_secure is True


def test_production_requires_virus_scanner_unless_explicitly_waived(monkeypatch):
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    base = {"app_env": "production", "secret_key": "x" * 40, "database_url": "postgresql+psycopg://u:p@h/d"}
    with pytest.raises(ValidationError, match="CLAMAV_HOST"):
        Settings(_env_file=None, **base)
    assert Settings(_env_file=None, allow_unscanned_uploads=True, **base).clamav_host is None


def test_docs_disabled_in_production(monkeypatch, db_url):
    from fastapi.testclient import TestClient

    from app.core.config import get_settings
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "y" * 40)
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/never-used")
    monkeypatch.setenv("CLAMAV_HOST", "clamav")
    get_settings.cache_clear()
    from app.main import create_app
    with TestClient(create_app()) as c:
        assert c.get("/api/docs").status_code == 404
        assert c.get("/api/openapi.json").status_code == 404
    get_settings.cache_clear()
