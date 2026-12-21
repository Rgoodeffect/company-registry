#!/bin/sh
# شهادة ذاتية التوقيع للتشغيل المحلي فقط. في الإنتاج استخدم Let's Encrypt أو شهادة الشركة الداخلية.
set -e
DIR="$(dirname "$0")/../nginx/certs"
NAME="${1:-registry.local}"
openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
  -keyout "$DIR/privkey.pem" -out "$DIR/fullchain.pem" \
  -subj "/CN=$NAME" -addext "subjectAltName=DNS:$NAME,DNS:localhost,IP:127.0.0.1"
chmod 600 "$DIR/privkey.pem"
echo "تم إنشاء الشهادة في $DIR"
