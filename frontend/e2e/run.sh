#!/usr/bin/env bash
# يشغّل اختبارات الواجهة من البداية: قاعدة SQLite جديدة، الخادم الخلفي، vite preview، ثم Playwright.
#   bash e2e/run.sh            (من مجلد frontend، بعد npm ci و pip install -r ../backend/requirements-dev.txt)
set -euo pipefail
# Chromium يستبدل أسماء الملفات غير اللاتينية بـ «download» إن لم تكن البيئة UTF-8
export LANG=C.UTF-8 LC_ALL=C.UTF-8
cd "$(dirname "$0")/.."
WORK=$(mktemp -d)
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$WORK"' EXIT
export DATABASE_URL="sqlite:///$WORK/e2e.db" APP_ENV=development COOKIE_SECURE=false STORAGE_DIR="$WORK/uploads" \
       PUBLIC_BASE_URL=http://127.0.0.1:4173 ALLOW_UNSCANNED_UPLOADS=true
python e2e/seed.py
(cd ../backend && exec uvicorn app.main:app --host 127.0.0.1 --port 8000 >"$WORK/api.log" 2>&1) &
npm run build >/dev/null
npx vite preview --host 127.0.0.1 --port 4173 --strictPort >"$WORK/web.log" 2>&1 &
for _ in $(seq 60); do curl -sf http://127.0.0.1:4173/api/health >/dev/null && break; sleep 0.5; done
npx playwright test --trace off "$@" || { echo "--- api.log"; tail -40 "$WORK/api.log"; exit 1; }
