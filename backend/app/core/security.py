"""تجزئة كلمات المرور (Argon2id) ورموز الجلسة (JWT) ورمز CSRF."""
from __future__ import annotations

import hmac
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings

_hasher = PasswordHasher()  # Argon2id بالإعدادات الموصى بها
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")
JWT_ALG = "HS256"
ACCESS_COOKIE = "access_token"
CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "X-CSRF-Token"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """يتحقق دائماً بتجزئة فعلية حتى لو لم يوجد المستخدم، لمساواة زمن الاستجابة."""
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def password_policy_errors(password: str, username: str | None = None) -> list[str]:
    s = get_settings()
    errors = []
    if len(password) < s.password_min_length:
        errors.append(f"يجب ألا تقل كلمة المرور عن {s.password_min_length} حرفاً")
    classes = sum(bool(re.search(p, password)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^\w\s]|_"))
    if classes < 3:
        errors.append("يجب أن تحتوي كلمة المرور على ثلاثة أنواع على الأقل: حروف صغيرة، كبيرة، أرقام، رموز")
    if username and username.lower() in password.lower():
        errors.append("يجب ألا تحتوي كلمة المرور على اسم المستخدم")
    return errors


def create_access_token(user_id: uuid.UUID, session_version: int) -> tuple[str, str, datetime]:
    """يعيد (jwt, csrf_token, expires_at). رمز CSRF مربوط بالجلسة داخل الـJWT."""
    s = get_settings()
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=s.access_token_minutes)
    csrf = secrets.token_urlsafe(32)
    payload = {
        "sub": str(user_id), "sv": session_version, "csrf": csrf,
        "iat": int(now.timestamp()), "exp": int(exp.timestamp()), "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, s.secret_key.get_secret_value(), algorithm=JWT_ALG), csrf, exp


def decode_access_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, get_settings().secret_key.get_secret_value(), algorithms=[JWT_ALG],
                          options={"require": ["sub", "sv", "csrf", "exp", "iat"]})
    except jwt.PyJWTError:
        return None


def csrf_matches(expected: str, *provided: str | None) -> bool:
    return all(p is not None and hmac.compare_digest(expected, p) for p in provided)
