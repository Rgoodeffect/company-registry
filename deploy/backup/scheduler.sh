#!/bin/sh
# تشغيل النسخ الاحتياطي مرة يومياً بعد BACKUP_RUN_AT (افتراضياً 02:30 بتوقيت TZ).
# إن كانت الخدمة متوقفة وقتها تُنسخ عند عودتها في اليوم نفسه. وعند الفشل تُعاد المحاولة بعد 30 دقيقة.
set -u
RUN_AT="${BACKUP_RUN_AT:-02:30}"
case "$RUN_AT" in [0-2][0-9]:[0-5][0-9]) ;; *) echo "BACKUP_RUN_AT بصيغة HH:MM" >&2; exit 2 ;; esac
RUN_MIN=$(( $(echo "$RUN_AT" | cut -c1-2 | sed 's/^0//') * 60 + $(echo "$RUN_AT" | cut -c4-5 | sed 's/^0//') ))
MARK="$BACKUP_DIR/.last_run_date"
echo "[backup-scheduler] يومياً بعد $RUN_AT ($(date +%Z))، إلى $BACKUP_DIR"
while :; do
  today=$(date +%F)
  now_min=$(( $(date +%H | sed 's/^0//') * 60 + $(date +%M | sed 's/^0//') ))
  if [ "$(cat "$MARK" 2>/dev/null)" != "$today" ] && [ "$now_min" -ge "$RUN_MIN" ]; then
    if /backup/backup.sh; then
      echo "$today" > "$MARK"
    else
      date '+%F %T' > "$BACKUP_DIR/LAST_FAILURE"
      echo "[backup-scheduler] فشلت النسخة؛ إعادة المحاولة بعد 30 دقيقة" >&2
      sleep 1800
      continue
    fi
  fi
  sleep 60
done
