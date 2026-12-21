"""واجهة تخزين المرفقات. المحلي مُنفَّذ؛ يمكن إضافة S3 بالواجهة نفسها دون تغيير بقية الكود."""
from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class StorageBackend(Protocol):
    def put(self, data: bytes) -> str: ...
    def get(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...


class LocalStorage:
    """ملفات بأسماء عشوائية (لا يُستعمل اسم المستخدم أبداً)، بصلاحية 0640 دون تنفيذ، ولا تُستبدل."""

    def __init__(self, root: str | os.PathLike):
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        if not key or any(c not in "0123456789abcdef/" for c in key) or ".." in key:
            raise ValueError("invalid storage key")
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise ValueError("invalid storage key")
        return p

    def put(self, data: bytes) -> str:
        token = secrets.token_hex(32)
        key = f"{token[:2]}/{token[2:4]}/{token}"
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
        # O_EXCL: لا كتابة فوق ملف قائم؛ 0o640: لا بت تنفيذ
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o640)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return key

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete_orphan(self, key: str) -> None:
        """يُستعمل فقط لإزالة ملف كُتب ثم فشلت المعاملة قبل تسجيله."""
        self._path(key).unlink(missing_ok=True)


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    s = get_settings()
    if _storage is None or _storage.root != Path(s.storage_dir).resolve():
        _storage = LocalStorage(s.storage_dir)
    return _storage
