#!/bin/sh
# تجربة استعادة كاملة على خادم Docker Compose، دون لمس بيانات الإنتاج. تُشغَّل من مجلد المشروع على الخادم:
#   deploy/backup/compose-restore-test.sh [20261223-023000]      (افتراضياً آخر نسخة ناجحة)
# 1) خدمة backup-tools تتحقق من بصمات النسخة وتستعيدها إلى قاعدة مؤقتة restore_test_* ومجلد مؤقت.
# 2) صورة api نفسها تفحص السلامة (الـmigration، وسلسلة التدقيق، وبصمة كل ملف، والأعداد مقارنة بالنسخة)
#    دون تشغيل الـmigrations ودون مزامنة الأدوار، كي يُفحص المستعاد كما هو.
# 3) حذف القاعدة والمجلد المؤقتين، نجح الفحص أو فشل.
# المجلد المؤقت خارج مجلد النسخ (المقفل على root) كي يقرأه مستخدم الخدمة في api.
set -eu
cd "$(dirname "$0")/../.."
STAMP=$(date +%Y%m%d%H%M%S)
TEST_DB="restore_test_$STAMP"
HOST_TMP=$(mktemp -d "${RESTORE_HOST_TMP:-/var/tmp}/registry-restore-XXXXXX")
chmod 0755 "$HOST_TMP"
# كلمة مرور قاعدة البيانات من .env، تُمرَّر عبر البيئة (-e PGPASSWORD) فلا تظهر في سطر الأوامر
PGPASSWORD=$(sed -n 's/^POSTGRES_PASSWORD=//p' .env | tail -n 1)
DBUSER=$(sed -n 's/^POSTGRES_USER=//p' .env | tail -n 1)
export PGPASSWORD

cleanup() {
  # الملفات المستعادة يملكها مستخدم الخدمة، فتُحذف من داخل الحاوية
  docker compose run --rm -T -v "$HOST_TMP:/restore-tmp" backup-tools \
    sh -c "dropdb --if-exists '$TEST_DB'; rm -rf /restore-tmp/t" >/dev/null 2>&1 \
    && rmdir "$HOST_TMP" 2>/dev/null \
    || echo "تنبيه: لم تُحذف القاعدة $TEST_DB أو المجلد $HOST_TMP؛ احذفهما يدوياً" >&2
}
trap cleanup EXIT INT TERM

docker compose run --rm -T -v "$HOST_TMP:/restore-tmp" \
  -e TEST_DB="$TEST_DB" -e TEST_DIR=/restore-tmp/t -e SKIP_CHECK=yes \
  backup-tools /backup/restore-test.sh ${1:+"/backups/$1"}

docker compose run --rm -T --no-deps --entrypoint python -v "$HOST_TMP:/restore-tmp:ro" \
  -e DATABASE_URL="postgresql+psycopg://$DBUSER@db:5432/$TEST_DB" -e PGPASSWORD \
  -e STORAGE_DIR=/restore-tmp/t/uploads \
  api -m app.cli check-integrity --manifest /restore-tmp/t/manifest.json
echo "نجحت تجربة الاستعادة"
