"""كتابة سجل التدقيق والتحقق من سلامة سلسلته."""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.models import AuditLog

GENESIS = "0" * 64
_PG_LOCK_KEY = 0x41554449  # "AUDI"


@dataclass
class RequestContext:
    ip: str | None = None
    user_agent: str | None = None
    request_id: str | None = None


def _canonical(entry: AuditLog) -> bytes:
    payload = {
        "at": entry.at.isoformat(), "actor_id": str(entry.actor_id) if entry.actor_id else None,
        "actor_username": entry.actor_username, "action": entry.action, "entity_type": entry.entity_type,
        "entity_id": entry.entity_id, "outcome": entry.outcome, "details": entry.details, "ip": entry.ip,
        "user_agent": entry.user_agent, "request_id": entry.request_id, "prev_hash": entry.prev_hash,
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode()


def record(db: Session, action: str, *, actor=None, entity_type: str | None = None,
           entity_id: str | uuid.UUID | None = None, details: dict | None = None,
           outcome: str = "success", ctx: RequestContext | None = None,
           actor_username: str | None = None) -> AuditLog:
    """يضيف قيداً ضمن المعاملة الحالية؛ يُحفظ مع التغيير نفسه أو لا يُحفظ أحدهما.

    على PostgreSQL يُقفل قفل استشاري حتى نهاية المعاملة لتسلسل السلسلة.
    القيد UNIQUE على prev_hash يمنع تفرع السلسلة في كل الأحوال.
    """
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _PG_LOCK_KEY})
    last = db.scalar(select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1))
    ctx = ctx or RequestContext()
    entry = AuditLog(
        at=utcnow(), actor_id=getattr(actor, "id", None),
        actor_username=getattr(actor, "username", None) or actor_username,
        action=action, entity_type=entity_type, entity_id=str(entity_id) if entity_id is not None else None,
        outcome=outcome, details=details, ip=ctx.ip, user_agent=(ctx.user_agent or "")[:300] or None,
        request_id=ctx.request_id, prev_hash=last or GENESIS,
    )
    entry.hash = hashlib.sha256(_canonical(entry)).hexdigest()
    db.add(entry)
    db.flush()
    return entry


def verify_chain(db: Session) -> dict:
    prev = GENESIS
    count = 0
    for entry in db.scalars(select(AuditLog).order_by(AuditLog.id).execution_options(yield_per=1000)):
        count += 1
        if entry.prev_hash != prev:
            return {"ok": False, "checked": count, "broken_at_id": entry.id, "reason": "prev_hash mismatch"}
        if hashlib.sha256(_canonical(entry)).hexdigest() != entry.hash:
            return {"ok": False, "checked": count, "broken_at_id": entry.id, "reason": "content hash mismatch"}
        prev = entry.hash
    return {"ok": True, "checked": count, "broken_at_id": None, "reason": None}
