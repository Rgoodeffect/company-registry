"""مزامنة الأدوار والصلاحيات والإعدادات الافتراضية مع قاعدة البيانات (آمنة للتكرار)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Category, DocumentType, Permission, Role, SystemSetting
from app.rbac.matrix import DEFAULT_SETTINGS, INITIAL_CATEGORIES, INITIAL_DOCUMENT_TYPES, PERMISSIONS, ROLES


def sync_rbac(db: Session) -> None:
    perms = {p.code: p for p in db.scalars(select(Permission))}
    for code, name in PERMISSIONS.items():
        if code not in perms:
            perms[code] = Permission(code=code, name_ar=name)
            db.add(perms[code])
        else:
            perms[code].name_ar = name
    db.flush()
    roles = {r.code: r for r in db.scalars(select(Role))}
    for code, spec in ROLES.items():
        role = roles.get(code) or Role(code=code, is_system=True)
        role.name_ar = spec["name_ar"]
        role.permissions = [perms[c] for c in spec["permissions"]]
        db.add(role)
    for key, spec in DEFAULT_SETTINGS.items():
        if db.get(SystemSetting, key) is None:  # لا تُستبدل قيمة ضبطتها الإدارة
            db.add(SystemSetting(key=key, value=spec["value"], scope=spec["scope"],
                                 description_ar=spec["description_ar"]))
    existing = {c.code for c in db.scalars(select(Category))}
    for i, spec in enumerate(INITIAL_CATEGORIES):
        if spec["code"] not in existing:  # لا تُستبدل تعديلات الإدارة ولا يُعاد ما حُذف
            db.add(Category(code=spec["code"], name_ar=spec["name_ar"], origin=spec["origin"],
                            sort_order=(i + 1) * 10))
    existing_types = {t.code for t in db.scalars(select(DocumentType))}
    for i, spec in enumerate(INITIAL_DOCUMENT_TYPES):
        if spec["code"] not in existing_types:
            db.add(DocumentType(**spec, allowed_mime=["application/pdf", "image/jpeg", "image/png"],
                                sort_order=(i + 1) * 10))
    db.commit()
