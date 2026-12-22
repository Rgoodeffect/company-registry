from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.api.routes import (audit, auth, categories, certificates, companies, document_types, documents, duplicates, health,
                            imports, notifications, reports, requests, settings, users)
from app.core.config import get_settings

log = logging.getLogger("app")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def create_app() -> FastAPI:
    s = get_settings()
    prod = s.app_env == "production"
    app = FastAPI(title=s.app_name, version="0.1.0",
                  docs_url=None if prod else "/api/docs", redoc_url=None,
                  openapi_url=None if prod else "/api/openapi.json")

    if s.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=True,
                           allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                           allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-ID"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("X-Request-ID", "")
        request.state.request_id = rid if 8 <= len(rid) <= 64 and rid.replace("-", "").isalnum() else uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/docs"):
            response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(StaleDataError)
    async def stale(request: Request, exc: StaleDataError):
        # تعديل متزامن اكتُشف أثناء الكتابة (القفل التفاؤلي): لا يُحفظ شيء، والجلسة تُلغى عند إغلاقها
        return JSONResponse({"detail": "عدّل مستخدم آخر هذا السجل في اللحظة نفسها؛ أعد تحميله ثم أعد المحاولة"},
                            status_code=409)

    @app.exception_handler(IntegrityError)
    async def integrity(request: Request, exc: IntegrityError):
        # قيد فريد خرقه طلب متزامن (مثل طلبين نشطين للشركة نفسها في اللحظة نفسها)
        log.warning("integrity conflict request_id=%s: %s", getattr(request.state, "request_id", None),
                    str(exc.orig)[:200])
        return JSONResponse({"detail": "تعارض مع سجل آخر محفوظ؛ أعد تحميل البيانات ثم أعد المحاولة"},
                            status_code=409)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        rid = getattr(request.state, "request_id", None)
        log.exception("unhandled error request_id=%s", rid)
        return JSONResponse({"detail": "حدث خطأ داخلي", "request_id": rid}, status_code=500)

    for r in (health.router, auth.router, users.router, audit.router, settings.router, categories.router,
              companies.router, duplicates.router, document_types.router, documents.router,
              requests.router, certificates.router, certificates.verify_router, notifications.router,
              reports.router, imports.router):
        app.include_router(r, prefix="/api")
    return app


app = create_app()
