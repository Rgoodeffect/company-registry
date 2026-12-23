#!/bin/sh
# فحص تشغيلي سريع على الخادم، للجدولة اليومية (cron) مع إرسال المخرجات بالبريد أو إلى نظام المراقبة.
#   deploy/scripts/ops-check.sh            → رمز الخروج 0 إن كان كل شيء سليماً، و1 مع سرد المشكلات
# يفحص: الخدمات تعمل، و/api/health عبر HTTPS، وصلاحية شهادة TLS، وعمر آخر نسخة احتياطية، والمساحة.
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT" || exit 1
NAME=$(sed -n 's/^SERVER_NAME=//p' .env 2>/dev/null | tail -n 1); NAME=${NAME:-registry.local}
BACKUPS=$(sed -n 's/^BACKUP_HOST_DIR=//p' .env 2>/dev/null | tail -n 1); BACKUPS=${BACKUPS:-$ROOT/backups}
CERT_WARN_DAYS=${CERT_WARN_DAYS:-21}; BACKUP_MAX_HOURS=${BACKUP_MAX_HOURS:-26}; DISK_MAX_PCT=${DISK_MAX_PCT:-85}
FAIL=0
bad() { echo "✗ $*"; FAIL=1; }
ok() { echo "✓ $*"; }

for s in db api scheduler clamav backup nginx; do
  if docker compose ps --status running -q "$s" 2>/dev/null | grep -q .; then ok "الخدمة $s تعمل"; else bad "الخدمة $s متوقفة"; fi
done

if curl -fsS --max-time 10 --resolve "$NAME:443:127.0.0.1" "https://$NAME/api/health" >/dev/null 2>&1; then
  ok "المنظومة ترد عبر HTTPS"
else
  bad "لا رد من https://$NAME/api/health (أو الشهادة غير موثوقة على هذا الخادم)"
fi

CERT=deploy/nginx/certs/fullchain.pem
if [ -f "$CERT" ]; then
  END=$(openssl x509 -in "$CERT" -noout -enddate | cut -d= -f2)
  if openssl x509 -in "$CERT" -noout -checkend $((CERT_WARN_DAYS * 86400)) >/dev/null; then ok "شهادة TLS سارية حتى $END"
  else bad "شهادة TLS تنتهي في $END (أقل من $CERT_WARN_DAYS يوماً)"; fi
else
  bad "لا شهادة TLS في $CERT"
fi

if [ -f "$BACKUPS/LAST_SUCCESS" ]; then
  LAST="$BACKUPS/$(cat "$BACKUPS/LAST_SUCCESS")"
  if [ -n "$(find "$LAST" -maxdepth 0 -mmin -$((BACKUP_MAX_HOURS * 60)) 2>/dev/null)" ]; then ok "آخر نسخة احتياطية: $LAST"
  else bad "آخر نسخة احتياطية ناجحة أقدم من $BACKUP_MAX_HOURS ساعة: $LAST"; fi
else
  bad "لا نسخة احتياطية ناجحة في $BACKUPS"
fi
if [ -f "$BACKUPS/LAST_FAILURE" ] && { [ ! -f "$BACKUPS/LAST_SUCCESS" ] || \
     [ -n "$(find "$BACKUPS/LAST_FAILURE" -newer "$BACKUPS/LAST_SUCCESS")" ]; }; then
  bad "فشلت آخر محاولة نسخ في $(cat "$BACKUPS/LAST_FAILURE")"
fi

for d in / /var/lib/docker "$BACKUPS"; do
  [ -d "$d" ] || continue
  PCT=$(df -P "$d" | awk 'NR==2 {sub("%","",$5); print $5}')
  if [ "$PCT" -lt "$DISK_MAX_PCT" ]; then ok "المساحة المستعملة في $d: $PCT%"; else bad "المساحة في $d: $PCT% (الحد $DISK_MAX_PCT%)"; fi
done
exit $FAIL
