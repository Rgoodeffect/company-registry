"""عميل clamd بسيط عبر TCP (بروتوكول INSTREAM)، دون اعتماديات خارجية."""
from __future__ import annotations

import socket
import struct

from app.core.config import get_settings

CHUNK = 64 * 1024


class ScannerUnavailable(Exception):
    pass


def scan_bytes(data: bytes) -> tuple[str, str | None]:
    """يعيد ('clean', None) أو ('infected', اسم التوقيع) أو ('skipped', سبب) إن لم يُضبط الماسح.
    يرفع ScannerUnavailable إن كان مضبوطاً وتعذّر الوصول إليه."""
    s = get_settings()
    if not s.clamav_host:
        return "skipped", "لم يُضبط ماسح الفيروسات"
    try:
        with socket.create_connection((s.clamav_host, s.clamav_port), timeout=s.clamav_timeout_seconds) as sock:
            sock.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), CHUNK):
                part = data[i:i + CHUNK]
                sock.sendall(struct.pack("!L", len(part)) + part)
            sock.sendall(struct.pack("!L", 0))
            reply = b""
            while not reply.endswith(b"\0"):
                chunk = sock.recv(4096)
                if not chunk:
                    break
                reply += chunk
    except OSError as e:
        raise ScannerUnavailable(str(e)) from e
    text = reply.rstrip(b"\0").decode("utf-8", "replace").strip()
    if text.endswith("OK") and "FOUND" not in text:
        return "clean", None
    if text.endswith("FOUND"):
        sig = text.split(":", 1)[-1].rsplit("FOUND", 1)[0].strip()
        return "infected", sig[:200]
    raise ScannerUnavailable(f"unexpected clamd reply: {text[:200]}")
