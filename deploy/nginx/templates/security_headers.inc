# رؤوس الأمان. تُضمَّن في الخادم وفي كل location يضيف رؤوساً خاصة به،
# لأن nginx لا يورّث add_header إلى كتلة تعرّف add_header لنفسها.
add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
add_header X-Content-Type-Options "nosniff" always;
add_header X-Frame-Options "DENY" always;
add_header Referrer-Policy "no-referrer" always;
add_header Permissions-Policy "camera=(), microphone=(), geolocation=()" always;
