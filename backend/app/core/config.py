"""إعدادات التطبيق من متغيرات البيئة (.env)."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_SECRET = "dev-only-insecure-secret-change-me-0000000000"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    app_name: str = "منظومة تسجيل الشركات"
    database_url: str = "sqlite:///./dev.db"
    secret_key: SecretStr = SecretStr(_DEV_SECRET)

    access_token_minutes: int = Field(30, ge=5, le=24 * 60)
    cookie_secure: bool = True
    cookie_domain: str | None = None

    login_max_attempts: int = Field(5, ge=3, le=20)
    lockout_minutes: int = Field(15, ge=1)
    password_min_length: int = Field(12, ge=10)

    timezone: str = "Africa/Tripoli"

    # التخزين: خارج جذر الويب دائماً، ولا يُقدَّم إلا عبر الواجهة البرمجية بعد التحقق من الصلاحية
    storage_backend: Literal["local"] = "local"
    storage_dir: str = "./var/uploads"
    # فحص الفيروسات (clamd عبر TCP). في الإنتاج إلزامي ما لم يُعطَّل صراحة بـ ALLOW_UNSCANNED_UPLOADS
    clamav_host: str | None = None
    clamav_port: int = 3310
    clamav_timeout_seconds: float = Field(30, gt=0)
    allow_unscanned_uploads: bool = False
    cors_origins: list[str] = []
    # العنوان العام للمنظومة كما يراه المستخدم؛ يُطبع في رمز QR للتحقق من الشهادة، مثل https://registry.local
    public_base_url: str | None = Field(None, pattern=r"^https?://[A-Za-z0-9.\-]+(:[0-9]+)?(/[A-Za-z0-9._~\-/]*)?$")

    # وقت تشغيل مهمة التنبيهات اليومية بتوقيت المنظومة (HH:MM)
    alerts_run_at: str = Field("06:00", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    # الحد الأقصى لعدد السجلات في تقرير واحد مصدَّر
    export_max_rows: int = Field(50000, ge=100, le=500000)
    export_pdf_max_rows: int = Field(1000, ge=100, le=5000)

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.app_env == "production":
            if self.secret_key.get_secret_value() == _DEV_SECRET or len(self.secret_key.get_secret_value()) < 32:
                raise ValueError("SECRET_KEY must be set to a random value of at least 32 characters in production")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
            if self.database_url.startswith("sqlite"):
                raise ValueError("SQLite is not allowed in production; use PostgreSQL")
            if not self.clamav_host and not self.allow_unscanned_uploads:
                raise ValueError("CLAMAV_HOST must be set in production (or ALLOW_UNSCANNED_UPLOADS=true, not recommended)")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
