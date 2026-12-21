.PHONY: venv test test-pg run migrate seed-rbac up down logs cert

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
