#!/usr/bin/env bash
# Smoke-test an existing web image without a backend, external network or published ports.
set -eu
docker run --rm -i --pull=never --network none --add-host backend:127.0.0.1 \
  "${1:?pass the local image built with infra/web.Dockerfile}" sh -eu <<'SH'
echo 'server { listen 127.0.0.1:8000; add_header Content-Security-Policy sandbox; return 204; }' >/etc/nginx/conf.d/fixture.conf
/docker-entrypoint.d/20-envsubst-on-templates.sh
nginx -t
nginx
# The application policy only permits same-origin fonts.
if grep -qi 'data:font/' /usr/share/nginx/html/assets/*.css; then
    echo 'Inline font blocked by the application CSP' >&2
    exit 1
fi
# Codex may only reach these addresses. Without HTTPS an open one answers 403 before any key check.
code() { curl -sS -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1$1"; }
for path in responses images/generations images/edits alpha/search; do test "$(code "/codex/v1/$path")" = 403; done
for path in codex/v1/models codex/v1/images/other codex/v1/alpha/other codex/v1/responses/x api/codex/relay/images/edits/ api/codex/check/; do
    test "$(code "/$path")" = 404
done
# A missing file would answer with the application's page, which the copied Mac command would run.
curl -fsS http://127.0.0.1/codex-mac.sh | head -1 | grep -Fx '#!/bin/bash'
for path in / /projects/1; do
    headers=$(curl -fsSI "http://127.0.0.1$path" | tr -d '\r')
    echo "$headers" | grep -Fx 'Server: nginx'
    echo "$headers" | grep -Fx 'X-Frame-Options: DENY'
    echo "$headers" | grep -F "Content-Security-Policy: default-src 'self';"
    if echo "$headers" | grep -F 'challenges.cloudflare.com'; then exit 1; fi
done
# The application policy must not replace or supplement a proxied file's own CSP.
policy=$(curl -fsSI http://127.0.0.1/api/files/1/preview/ | tr -d '\r' | grep -i '^Content-Security-Policy:')
test "$policy" = 'Content-Security-Policy: sandbox'
# An AI client looks for this file: the page of the site instead would end its sign-in.
test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1/.well-known/oauth-authorization-server)" = 204
PHASE_TURNSTILE=1 /docker-entrypoint.d/20-envsubst-on-templates.sh
nginx -t
grep -F 'map "1" $phase_challenge' /etc/nginx/conf.d/00-phase-security.conf
nginx -s reload
for n in 1 2 3 4 5; do
    headers=$(curl -fsSI http://127.0.0.1/login)
    if echo "$headers" | grep -Fq "script-src 'self' https://challenges.cloudflare.com;"; then break; fi
    sleep 1
done
echo "$headers" | grep -F "script-src 'self' https://challenges.cloudflare.com;"
echo "$headers" | grep -F 'frame-src blob: https://challenges.cloudflare.com;'
SH
