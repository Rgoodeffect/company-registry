# syntax=docker/dockerfile:1
# البناء: الواجهة الأمامية ثم nginx يخدمها ويمرر /api إلى الخادم الخلفي.
FROM node:22-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
# شهادة CA إضافية اختيارية لبيئات فيها وكيل يفحص TLS (كما في الخادم الخلفي). لا تُنسخ إلى الصورة.
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/extra_ca; fi; \
    npm ci --no-audit --no-fund
COPY tsconfig.json vite.config.ts index.html ./
COPY public ./public
COPY src ./src
RUN npm run build

FROM nginx:1.27-alpine
ENV TZ=Africa/Tripoli
COPY --from=build /src/dist /usr/share/nginx/html
# القوالب (default.conf.template وملفات .inc) تُركَّب من deploy/nginx/templates في docker-compose
