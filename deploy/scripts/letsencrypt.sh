#!/bin/sh
# شهادة Let's Encrypt عبر certbot على المضيف بطريقة webroot (لا يتوقف Nginx).
# الشرط: الاسم SERVER_NAME يُحل علناً إلى الخادم، والمنفذ 80 مفتوح من الإنترنت.
# لخادم داخلي لا يصل إليه الإنترنت استعمل شهادة الشركة الداخلية: install-cert.sh
#
#   sudo deploy/scripts/letsencrypt.sh registry.example.ly admin@example.ly    أول إصدار
# التجديد تلقائي بمؤقت certbot (systemd)، ويثبّت الخطاف المسجَّل الشهادة الجديدة ويعيد تحميل Nginx.
set -eu
NAME="${1:?اسم الخادم مطلوب}"
EMAIL="${2:?بريد التنبيهات مطلوب (انتهاء الشهادة)}"
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
WEBROOT="$ROOT/deploy/nginx/acme"
command -v certbot >/dev/null || { echo "ثبّت certbot أولاً: sudo apt install certbot" >&2; exit 1; }

HOOK=/etc/letsencrypt/renewal-hooks/deploy/company-registry.sh
mkdir -p "$(dirname "$HOOK")"
cat > "$HOOK" <<HOOKEOF
#!/bin/sh
# مُولَّد من deploy/scripts/letsencrypt.sh
set -e
[ "\$RENEWED_LINEAGE" = "/etc/letsencrypt/live/$NAME" ] || exit 0
"$ROOT/deploy/scripts/install-cert.sh" "\$RENEWED_LINEAGE/fullchain.pem" "\$RENEWED_LINEAGE/privkey.pem" "$NAME"
HOOKEOF
chmod 0755 "$HOOK"

# أول مرة لا شهادة بعد: install-cert.sh يحتاج Nginx يعمل، فتُستعمل شهادة مؤقتة حتى يُصدر الحقيقي
if [ ! -f "$ROOT/deploy/nginx/certs/fullchain.pem" ]; then
  "$ROOT/deploy/scripts/dev-selfsigned-cert.sh" "$NAME"
  (cd "$ROOT" && docker compose up -d nginx)
fi

certbot certonly --webroot -w "$WEBROOT" -d "$NAME" --email "$EMAIL" --agree-tos --no-eff-email \
  --non-interactive --keep-until-expiring
RENEWED_LINEAGE="/etc/letsencrypt/live/$NAME" sh "$HOOK"
echo "تمت. فحص التجديد: sudo certbot renew --dry-run"
