#!/bin/sh
# تثبيت شهادة TLS (من Let's Encrypt أو من CA الشركة الداخلية) ثم إعادة تحميل Nginx دون انقطاع.
#   sudo deploy/scripts/install-cert.sh fullchain.pem privkey.pem registry.example.ly
# fullchain.pem: شهادة الخادم ثم الشهادات الوسيطة (دون الجذر). يُتحقق قبل التثبيت من:
# تطابق المفتاح والشهادة، وأن الاسم ضمن subjectAltName، وأن الشهادة سارية لـ 14 يوماً على الأقل.
set -eu
CHAIN="${1:?مسار fullchain.pem}"
KEY="${2:?مسار privkey.pem}"
NAME="${3:?اسم الخادم}"
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
DEST="$ROOT/deploy/nginx/certs"
die() { echo "فشل: $*" >&2; exit 1; }

openssl x509 -in "$CHAIN" -noout >/dev/null 2>&1 || die "$CHAIN ليست شهادة PEM"
CERT_PUB=$(openssl x509 -in "$CHAIN" -noout -pubkey | openssl sha256)
KEY_PUB=$(openssl pkey -in "$KEY" -pubout 2>/dev/null | openssl sha256) || die "تعذرت قراءة المفتاح"
[ "$CERT_PUB" = "$KEY_PUB" ] || die "المفتاح لا يطابق الشهادة"
openssl x509 -in "$CHAIN" -noout -checkhost "$NAME" | grep -q "does match" || die "الاسم $NAME ليس في الشهادة"
openssl x509 -in "$CHAIN" -noout -checkend $((14 * 86400)) >/dev/null || die "الشهادة منتهية أو تنتهي خلال 14 يوماً"
[ "$(grep -c 'BEGIN CERTIFICATE' "$CHAIN")" -ge 2 ] || \
  echo "تنبيه: الملف فيه شهادة واحدة؛ إن صدرت من CA وسيطة فأضفها بعد شهادة الخادم وإلا رفضتها بعض المتصفحات" >&2

mkdir -p "$DEST"
umask 077
cp "$CHAIN" "$DEST/fullchain.pem.new" && cp "$KEY" "$DEST/privkey.pem.new"
chmod 0644 "$DEST/fullchain.pem.new"; chmod 0600 "$DEST/privkey.pem.new"
mv "$DEST/fullchain.pem.new" "$DEST/fullchain.pem"; mv "$DEST/privkey.pem.new" "$DEST/privkey.pem"
echo "ثُبّتت الشهادة: $(openssl x509 -in "$DEST/fullchain.pem" -noout -subject -enddate | tr '\n' ' ')"

if command -v docker >/dev/null && (cd "$ROOT" && docker compose ps --status running nginx -q 2>/dev/null | grep -q .); then
  (cd "$ROOT" && docker compose exec -T nginx nginx -t && docker compose exec -T nginx nginx -s reload) \
    || die "رفض Nginx الإعداد الجديد؛ الخدمة ما زالت بالشهادة السابقة في الذاكرة"
  echo "أُعيد تحميل Nginx"
fi
