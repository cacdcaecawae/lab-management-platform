# Body-free access check. Only a validated caller key can reach the private gateway.
location = /api/codex/check/ {
    internal;
    proxy_pass http://backend:8000/_internal/codex/check/;
    proxy_method GET;
    proxy_pass_request_body off;
    proxy_pass_request_headers off;
    proxy_set_header Content-Length "";
    proxy_set_header Host $host;
    proxy_set_header X-Phase-Routing 1;
    proxy_set_header X-Phase-Endpoint $codex_endpoint;
    proxy_set_header Authorization $http_authorization;
}

location ^~ /api/codex/relay/ { internal; }

# Codex draws, edits pictures and searches the web at addresses of their own.
location ~ ^/codex/v1/(?<codex_endpoint>responses|images/generations|images/edits|alpha/search)$ {
    if ($scheme != https) { return 403; }
    error_page 418 = @codex_socket;
    if ($request_method = GET) { return 418; }
    if ($request_method != POST) { return 405; }
    client_max_body_size 32m;
    auth_request /api/codex/check/;
    # Resolve the separate container at request time. Gateway downtime must not prevent the site starting.
    resolver 127.0.0.11 valid=20s ipv6=off;
    # The auth response chooses one of two internal routes. Never accept a host from the caller.
    auth_request_set $gateway $upstream_http_x_phase_route;
    auth_request_set $caller_auth $upstream_http_x_phase_authorization;
    proxy_pass $gateway;
    proxy_http_version 1.1;
    proxy_pass_request_headers off;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Authorization $caller_auth;
    proxy_hide_header X-Phase-Authorization;
    proxy_set_header Content-Type application/json;
    proxy_set_header Accept text/event-stream;
    proxy_set_header Connection "";
    proxy_hide_header Set-Cookie;
    proxy_ignore_headers X-Accel-Redirect;
    proxy_buffering off;
    proxy_read_timeout 600s;
    proxy_next_upstream off;
}

# The relay rechecks the Phase key on every client message. Never pass a site cookie to it.
location @codex_socket {
    if ($http_origin != "") { return 403; }
    access_log off;
    proxy_pass http://backend:8092;
    proxy_http_version 1.1;
    proxy_pass_request_body off;
    proxy_pass_request_headers off;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Authorization $http_authorization;
    proxy_set_header X-Phase-Probe $http_x_phase_probe;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Sec-WebSocket-Version $http_sec_websocket_version;
    proxy_set_header Sec-WebSocket-Key $http_sec_websocket_key;
    proxy_read_timeout 600s;
    proxy_next_upstream off;
}
location /codex/v1/ { return 404; }
