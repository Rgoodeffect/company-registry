#!/bin/sh
set -e
# تطبيق migrations ومزامنة الأدوار قبل بدء الخدمة (آمنة للتكرار)
alembic upgrade head
python -m app.cli seed-rbac
exec "$@"
