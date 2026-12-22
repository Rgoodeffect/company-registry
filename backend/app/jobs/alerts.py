"""مهمة التنبيهات اليومية.

    python -m app.jobs.alerts --once    تشغيل واحد الآن (للتجربة أو من cron خارجي)
    python -m app.jobs.alerts --loop    خدمة دائمة: تُشغّل المهمة مرة يومياً بعد ALERTS_RUN_AT بتوقيت المنظومة،
                                        وتلحق بالتشغيل الفائت إن كانت الخدمة متوقفة وقته.
"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from datetime import datetime

from app.core.config import get_settings
from app.core.time import local_tz, today_local
from app.db.session import new_session
from app.services import alerts

log = logging.getLogger("alerts")
CHECK_EVERY_SECONDS = 300
_stop = False


def run_once(trigger: str = "scheduled") -> int:
    with new_session() as db:
        try:
            run = alerts.run_alerts(db, trigger=trigger)
        except Exception as e:  # يُسجَّل الفشل في التدقيق ثم يُعاد المحاولة في الدورة التالية
            log.exception("alerts run failed")
            alerts.record_failure(db, trigger=trigger, user=None, error=f"{type(e).__name__}: {e}")
            return 1
        log.info("alerts run %s: created=%s closed=%s docs=%s certs=%s", run.run_date, run.created_count,
                 run.closed_count, run.scanned_documents, run.scanned_certificates)
        return 0


def due_now(now: datetime | None = None) -> bool:
    now = (now or datetime.now(local_tz())).astimezone(local_tz())
    hh, mm = map(int, get_settings().alerts_run_at.split(":"))
    if (now.hour, now.minute) < (hh, mm):
        return False
    with new_session() as db:
        return not alerts.scheduled_ran_today(db, today_local(now))


def loop() -> int:
    def _term(*_):
        global _stop
        _stop = True
    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGINT, _term)
    log.info("alerts scheduler started; daily at %s (%s)", get_settings().alerts_run_at, get_settings().timezone)
    while not _stop:
        try:
            if due_now():
                run_once()
        except Exception:
            log.exception("scheduler iteration failed")
        for _ in range(CHECK_EVERY_SECONDS):
            if _stop:
                break
            time.sleep(1)
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    p = argparse.ArgumentParser(prog="python -m app.jobs.alerts")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--once", action="store_true")
    g.add_argument("--loop", action="store_true")
    a = p.parse_args(argv)
    return run_once() if a.once else loop()


if __name__ == "__main__":
    sys.exit(main())
