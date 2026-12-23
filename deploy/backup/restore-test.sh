#!/bin/sh
# تجربة استعادة كاملة دون لمس بيانات الإنتاج: قاعدة مؤقتة ومجلد مؤقت، ثم فحص السلامة، ثم الحذف.
#   restore-test.sh [/backups/20261223-023000]     (افتراضياً آخر نسخة ناجحة)
# المتغيرات: PG* (للاتصال بالخادم؛ PGDATABASE قاعدة يمكن إنشاء غيرها منها)  BACKUP_DIR  RESTORE_TMP (افتراضياً $BACKUP_DIR)
#            CHECK_CMD: أمر فحص السلامة، يُعطى DATABASE_NAME وSTORAGE_DIR وMANIFEST في البيئة.
#            افتراضياً: python -m app.cli check-integrity (من مجلد backend)
#            KEEP_RESTORE=yes لإبقاء القاعدة والمجلد المؤقتين للفحص اليدوي
#            SKIP_CHECK=yes للاستعادة فقط (يتولى الفحصَ مشغّلٌ آخر، كما في compose-restore-test.sh)
#            TEST_DB وTEST_DIR لتسمية القاعدة والمجلد المؤقتين (افتراضياً بالتاريخ والوقت)
set -eu
: "${BACKUP_DIR:?BACKUP_DIR مطلوب}"
HERE=$(cd "$(dirname "$0")" && pwd)
SRC="${1:-}"
if [ -z "$SRC" ]; then
  [ -f "$BACKUP_DIR/LAST_SUCCESS" ] || { echo "لا نسخة ناجحة في $BACKUP_DIR" >&2; exit 1; }
  SRC="$BACKUP_DIR/$(cat "$BACKUP_DIR/LAST_SUCCESS")"
fi
STAMP=$(date +%Y%m%d%H%M%S)
TEST_DB="${TEST_DB:-restore_test_$STAMP}"
TEST_DIR="${TEST_DIR:-${RESTORE_TMP:-$BACKUP_DIR}/.restore-test-$STAMP}"
case "$TEST_DB" in restore_test_*) ;; *) echo "اسم القاعدة المؤقتة يجب أن يبدأ بـ restore_test_" >&2; exit 2 ;; esac
log() { echo "[restore-test $(date '+%F %T')] $*"; }

cleanup() {
  if [ "${KEEP_RESTORE:-}" = "yes" ]; then
    log "أُبقيت القاعدة $TEST_DB والمجلد $TEST_DIR"
    return
  fi
  dropdb --if-exists "$TEST_DB" 2>/dev/null || true
  rm -rf "$TEST_DIR"
}
trap cleanup EXIT INT TERM

log "النسخة: $SRC"
createdb "$TEST_DB"
mkdir -p "$TEST_DIR/uploads"
PGDATABASE="$TEST_DB" UPLOADS_DIR="$TEST_DIR/uploads" "$HERE/restore.sh" "$SRC"
# نسخة من manifest يقرؤها الفحص ولو كان مجلد النسخ مقفلاً على مستخدم الخدمة
cp "$SRC/manifest.json" "$TEST_DIR/manifest.json" && chmod 0644 "$TEST_DIR/manifest.json"
if [ "${SKIP_CHECK:-}" = "yes" ]; then
  log "استُعيدت إلى $TEST_DB و$TEST_DIR (دون فحص)"
  exit 0
fi

log "فحص السلامة على النسخة المستعادة …"
export DATABASE_NAME="$TEST_DB" STORAGE_DIR="$TEST_DIR/uploads" MANIFEST="$TEST_DIR/manifest.json"
if [ -n "${CHECK_CMD:-}" ]; then
  sh -c "$CHECK_CMD"
else
  # psycopg يأخذ كلمة المرور من PGPASSWORD
  DATABASE_URL="postgresql+psycopg://${PGUSER:-postgres}@${PGHOST:-localhost}:${PGPORT:-5432}/$TEST_DB" \
    python -m app.cli check-integrity --manifest "$MANIFEST"
fi
log "نجحت تجربة الاستعادة: $SRC"
