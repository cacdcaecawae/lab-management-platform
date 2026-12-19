#!/usr/bin/env bash
# Smoke-test an existing web image without a backend, external network or published ports.
set -eu
docker run --rm -i --pull=never --network none --add-host backend:127.0.0.1 \
  "${1:?pass the local image built with infra/web.Dockerfile}" sh -eu <<'SH'
echo 'server { listen 127.0.0.1:8000; add_header Content-Security-Policy sandbox; return 204; }' >/etc/nginx/conf.d/fixture.conf
nginx -t
nginx
for path in / /projects/1; do
    headers=$(curl -fsSI "http://127.0.0.1$path" | tr -d '\r')
    echo "$headers" | grep -Fx 'Server: nginx'
    echo "$headers" | grep -Fx 'X-Frame-Options: DENY'
    echo "$headers" | grep -F "Content-Security-Policy: default-src 'self';"
done
# The application policy must not replace or supplement a proxied file's own CSP.
policy=$(curl -fsSI http://127.0.0.1/api/files/1/preview/ | tr -d '\r' | grep -i '^Content-Security-Policy:')
test "$policy" = 'Content-Security-Policy: sandbox'
SH
