#!/bin/sh
# نسخة احتياطية كاملة: قاعدة البيانات (pg_dump بالصيغة المخصصة) + المرفقات والشهادات (tar.gz)
# + manifest.json (الـmigration وأعداد الجداول مأخوذة من الـdump نفسه) + SHA256SUMS.
#
# المتغيرات: PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE  UPLOADS_DIR  BACKUP_DIR
#            BACKUP_KEEP_DAYS (افتراضياً 14)  BACKUP_KEEP_MIN (أقل عدد يُحتفظ به دائماً، افتراضياً 7)
#
# ترتيب الخطوات مقصود: قاعدة البيانات أولاً ثم الملفات. الملف يُكتب قبل تثبيت سجله، والملفات لا تُحذف
# ولا تُستبدل، فكل ملف يشير إليه الـdump موجود حتماً في أرشيف الملفات الذي يليه.
set -eu
umask 077

: "${PGDATABASE:?PGDATABASE مطلوب}" "${UPLOADS_DIR:?UPLOADS_DIR مطلوب}" "${BACKUP_DIR:?BACKUP_DIR مطلوب}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
KEEP_MIN="${BACKUP_KEEP_MIN:-7}"
# يجب أن تطابق COUNTED_TABLES في backend/app/services/integrity.py
TABLES="users companies company_phones duplicate_candidates company_documents document_versions
registration_requests workflow_events certificates certificate_events notifications import_batches import_rows
audit_logs"

log() { echo "[backup $(date '+%F %T')] $*"; }
die() { log "فشل: $*" >&2; exit 1; }

mkdir -p "$BACKUP_DIR"
[ -d "$UPLOADS_DIR" ] || die "مجلد المرفقات غير موجود: $UPLOADS_DIR"
LOCK="$BACKUP_DIR/.lock"
mkdir "$LOCK" 2>/dev/null || die "نسخة أخرى قيد التنفيذ (احذف $LOCK إن تأكدت أنها توقفت)"
STAMP=$(date +%Y%m%d-%H%M%S)
WORK="$BACKUP_DIR/.partial-$STAMP"
cleanup() { rm -rf "$WORK"; rmdir "$LOCK" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
mkdir "$WORK"

log "قاعدة البيانات $PGDATABASE …"
pg_dump --format=custom --compress=6 --file="$WORK/db.dump" || die "pg_dump"

log "التحقق من الـdump وعدّ سجلاته …"
# قراءة الـdump كاملاً تتحقق من سلامته، والعدّ منه يطابق لحظة النسخ تماماً ولو تغيّرت القاعدة أثناءها
pg_restore --data-only --file=- "$WORK/db.dump" | awk -v tables="$TABLES" '
  BEGIN { n = split(tables, t, /[ \n]+/); for (i = 1; i <= n; i++) if (t[i] != "") c[t[i]] = 0 }
  /^COPY / { split($2, p, "."); cur = p[2]; next }
  /^\\\.$/ { cur = ""; next }
  cur == "alembic_version" { rev = $1 }
  cur != "" && (cur in c) { c[cur]++ }
  END {
    printf "{\"alembic_revision\": \"%s\", \"counts\": {", rev
    sep = ""; for (i = 1; i <= n; i++) if (t[i] != "") { printf "%s\"%s\": %d", sep, t[i], c[t[i]]; sep = ", " }
    printf "}}"
  }' > "$WORK/counts.json" || die "قراءة الـdump"
grep -q '"alembic_revision": "[0-9a-z_]' "$WORK/counts.json" || die "الـdump بلا alembic_version"

log "المرفقات والشهادات من $UPLOADS_DIR …"
FILES=$(find "$UPLOADS_DIR" -type f | wc -l | tr -d ' ')
tar -C "$UPLOADS_DIR" -czf "$WORK/uploads.tar.gz" . || die "tar"
tar -tzf "$WORK/uploads.tar.gz" > /dev/null || die "أرشيف المرفقات تالف"

COUNTS=$(cat "$WORK/counts.json")
PGVER=$(pg_dump --version | sed 's/"//g')
cat > "$WORK/manifest.json" <<JSON
{
  "format": 1,
  "created_at": "$(date '+%Y-%m-%dT%H:%M:%S%z')",
  "database": "$PGDATABASE",
  "pg_dump": "$PGVER",
  "upload_files": $FILES,
  "app_version": "${APP_VERSION:-}",
  ${COUNTS#\{}
JSON
rm "$WORK/counts.json"
(cd "$WORK" && sha256sum db.dump uploads.tar.gz manifest.json > SHA256SUMS)

mv "$WORK" "$BACKUP_DIR/$STAMP"
echo "$STAMP" > "$BACKUP_DIR/LAST_SUCCESS"
SIZE=$(du -sh "$BACKUP_DIR/$STAMP" | cut -f1)
log "تمت: $BACKUP_DIR/$STAMP ($SIZE، $FILES ملفاً)"

# الاحتفاظ: يُحذف ما هو أقدم من KEEP_DAYS يوماً، مع إبقاء أحدث KEEP_MIN نسخة دائماً
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -name '20??????-??????' | sort -r | tail -n +"$((KEEP_MIN + 1))" | while read -r old; do
  if [ -n "$(find "$old" -maxdepth 0 -mtime +"$KEEP_DAYS")" ]; then
    log "حذف نسخة قديمة: $old"
    rm -rf "$old"
  fi
done
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -name '.partial-*' -mtime +1 -exec rm -rf {} + 2>/dev/null || true
