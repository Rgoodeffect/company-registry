# syntax=docker/dockerfile:1
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 TZ=Africa/Tripoli
# Pango/HarfBuzz لتشكيل النص العربي في ملفات الشهادات (WeasyPrint)، وخط Amiri العربي
RUN apt-get update && apt-get install -y --no-install-recommends tzdata libpango-1.0-0 libpangoft2-1.0-0 \
        libharfbuzz-subset0 fonts-hosny-amiri fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --home /app app
WORKDIR /app
COPY requirements.txt .
# شهادة CA إضافية اختيارية لبيئات فيها وكيل يفحص TLS (شائع في الشبكات المؤسسية):
#   docker compose build --secret id=extra_ca,src=/path/to/ca.crt   (أو EXTRA_CA_FILE في compose)
# لا تُنسخ الشهادة إلى الصورة النهائية.
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    pip install -r requirements.txt
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod 0755 /usr/local/bin/docker-entrypoint.sh \
    && mkdir -p /data/uploads && chown app:app /data/uploads && chmod 0750 /data/uploads
USER app
EXPOSE 8000
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "2"]
