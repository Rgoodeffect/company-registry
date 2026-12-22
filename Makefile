.PHONY: venv test test-pg run migrate seed-rbac up down logs cert web-install web web-test web-build web-e2e

venv:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

test:
	cd backend && .venv/bin/python -m pytest

# يتطلب خادم PostgreSQL للاختبار: TEST_DATABASE_URL=postgresql+psycopg://user@host:port/db
test-pg:
	cd backend && PGTZ=Africa/Tripoli .venv/bin/python -m pytest

migrate:
	cd backend && .venv/bin/alembic upgrade head

seed-rbac:
	cd backend && .venv/bin/python -m app.cli seed-rbac

run: migrate seed-rbac
	cd backend && APP_ENV=development COOKIE_SECURE=false .venv/bin/uvicorn app.main:app --reload

cert:
	./deploy/scripts/dev-selfsigned-cert.sh

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api nginx

web-install:
	cd frontend && npm ci

web:
	cd frontend && npm run dev

web-test:
	cd frontend && npm run typecheck && npm test

web-build:
	cd frontend && npm run build

# يتطلب البيئة الافتراضية للخادم الخلفي مفعّلة (أو python فيه المتطلبات)
web-e2e:
	cd frontend && PATH="$(CURDIR)/backend/.venv/bin:$$PATH" bash e2e/run.sh
