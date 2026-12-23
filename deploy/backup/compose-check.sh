#!/bin/sh
# فحص سلامة بيانات المنظومة الحالية (بعد استعادة فعلية مثلاً) بصورة api نفسها، دون migrations.
#   deploy/backup/compose-check.sh                    فحص فقط
#   deploy/backup/compose-check.sh 20261223-023000    ومطابقة الأعداد والـmigration للنسخة المستعادة
set -eu
cd "$(dirname "$0")/../.."
BACKUPS=$(sed -n 's/^BACKUP_HOST_DIR=//p' .env | tail -n 1)
BACKUPS=${BACKUPS:-./backups}
if [ -n "${1:-}" ]; then
  [ -f "$BACKUPS/$1/manifest.json" ] || { echo "لا manifest.json في $BACKUPS/$1" >&2; exit 1; }
  # manifest وحده في مجلد مؤقت يقرؤه مستخدم الخدمة (مجلد النسخ مقفل على root)
  TMP=$(mktemp -d)
  trap 'rm -rf "$TMP"' EXIT INT TERM
  cp "$BACKUPS/$1/manifest.json" "$TMP/manifest.json" && chmod 0755 "$TMP" && chmod 0644 "$TMP/manifest.json"
  docker compose run --rm -T --no-deps --entrypoint python -v "$TMP:/restore-manifest:ro" \
    api -m app.cli check-integrity --manifest /restore-manifest/manifest.json
else
  docker compose run --rm -T --no-deps --entrypoint python api -m app.cli check-integrity
fi
