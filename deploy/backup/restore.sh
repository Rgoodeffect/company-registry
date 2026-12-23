#!/bin/sh
# استعادة نسخة احتياطية إلى قاعدة بيانات ومجلد مرفقات.
#   restore.sh /backups/20261223-023000
# المتغيرات: PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE (قاعدة الهدف)  UPLOADS_DIR (مجلد الهدف)
#            UPLOADS_UID/UPLOADS_GID (مالك الملفات بعد الاستخراج، افتراضياً 10001 مستخدم خدمة api)
#            RESTORE_FORCE=yes للاستعادة فوق قاعدة أو مجلد غير فارغين (بعد إيقاف الخدمات)
#
# لا يغيّر شيئاً قبل التحقق من بصمات الملفات. القاعدة تُستعاد في معاملة واحدة: كلها أو لا شيء.
set -eu
SRC="${1:?مسار النسخة مطلوب}"
: "${PGDATABASE:?PGDATABASE مطلوب}" "${UPLOADS_DIR:?UPLOADS_DIR مطلوب}"
log() { echo "[restore $(date '+%F %T')] $*"; }
die() { log "فشل: $*" >&2; exit 1; }

[ -f "$SRC/SHA256SUMS" ] || die "لا SHA256SUMS في $SRC"
log "التحقق من بصمات النسخة …"
(cd "$SRC" && sha256sum -c SHA256SUMS) || die "النسخة تالفة أو معدّلة"

TABLES=$(psql -Atc "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'") || die "الاتصال بقاعدة الهدف"
mkdir -p "$UPLOADS_DIR"
NONEMPTY=$(find "$UPLOADS_DIR" -mindepth 1 -maxdepth 1 | head -n 1)
CLEAN=""
if [ "$TABLES" != "0" ] || [ -n "$NONEMPTY" ]; then
  [ "${RESTORE_FORCE:-}" = "yes" ] || die "الهدف غير فارغ (جداول: $TABLES، مرفقات: ${NONEMPTY:-لا}). أوقف الخدمات، ثم أعد التشغيل بـ RESTORE_FORCE=yes"
  log "تحذير: استعادة فوق بيانات قائمة (RESTORE_FORCE=yes)"
  CLEAN="--clean --if-exists"
fi

log "قاعدة البيانات → $PGDATABASE …"
# shellcheck disable=SC2086
pg_restore --exit-on-error --single-transaction --no-owner --no-privileges $CLEAN \
  --dbname="$PGDATABASE" "$SRC/db.dump" || die "pg_restore (لم يتغير شيء في القاعدة)"

log "المرفقات والشهادات → $UPLOADS_DIR …"
tar -C "$UPLOADS_DIR" -xzf "$SRC/uploads.tar.gz" || die "استخراج المرفقات"
if [ "$(id -u)" = "0" ]; then
  chown -R "${UPLOADS_UID:-10001}:${UPLOADS_GID:-10001}" "$UPLOADS_DIR"
fi
find "$UPLOADS_DIR" -type d -exec chmod 0750 {} + && find "$UPLOADS_DIR" -type f -exec chmod 0640 {} +
log "تمت الاستعادة من $SRC. شغّل فحص السلامة: python -m app.cli check-integrity --manifest $SRC/manifest.json"
