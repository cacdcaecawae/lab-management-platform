# Shared HTTP/HTTPS application paths. Included from a server block.
    # Matches MAX_UPLOAD_SIZE (2GB) plus multipart overhead. Request buffering stays on so
    # slow client uploads do not tie up Gunicorn workers.
    client_max_body_size 2100m;
    client_body_timeout 600s;

    # Applied at server level so HTTPS HSTS (nginx.https.conf.template) is inherited everywhere;
    # API locations hide upstream duplicates from Django's SecurityMiddleware.
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;
    add_header Referrer-Policy "same-origin" always;
    add_header Content-Security-Policy $phase_csp always;
    include /etc/nginx/lab/codex/*.inc;

    # Both peers authenticate in the first frame. Avoid logging private device paths.
    location ^~ /ws/codex/ {
        access_log off;
        proxy_pass http://backend:8091;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 60s;
        proxy_buffering off;
    }

    location /api/ {
        proxy_pass http://backend:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_hide_header X-Content-Type-Options;
        proxy_hide_header X-Frame-Options;
        proxy_hide_header Referrer-Policy;
        proxy_read_timeout 600s;
        proxy_send_timeout 600s;
        # AI attachments are limited to 8 MiB plus multipart overhead.
        location /api/ai/ {
            client_max_body_size 9m;
            proxy_pass http://backend:8000;
        }
    }

    # Where an AI client finds out how to sign in (backend agent_access/oauth.py).
    location ^~ /.well-known/oauth- {
        proxy_pass http://backend:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_hide_header X-Content-Type-Options;
        proxy_hide_header X-Frame-Options;
        proxy_hide_header Referrer-Policy;
    }

    location = /api/auth/login/ {
        limit_req zone=login burst=20 nodelay;
        limit_req_status 429;
        proxy_pass http://backend:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_hide_header X-Content-Type-Options;
        proxy_hide_header X-Frame-Options;
        proxy_hide_header Referrer-Policy;
    }

    # Progress of an update started in 系统管理 → 版本 (scripts/update-agent.sh). Static: the backend is stopped meanwhile.
    location = /update-status.json {
        alias /srv/update-status/status.json;
        expires -1;
    }

    # 系统后台 is not on the public port: see nginx.admin.inc.
    location /admin/ {
        return 404;
    }

    # Hashed Vite assets can be cached long-term; index.html must revalidate after upgrades.
    # Uses `expires` instead of `add_header` so server-level security / HSTS headers stay inherited.
    location ^~ /assets/ {
        root /usr/share/nginx/html;
        expires 1y;
        # Only the bundle: it holds no secrets, so compression cannot leak one (BREACH); API replies stay uncompressed.
        gzip on;
        gzip_comp_level 6;
        gzip_types text/css application/javascript text/javascript image/svg+xml;
        gzip_vary on;
    }

    location = /index.html {
        root /usr/share/nginx/html;
        expires -1;
    }

    # Vue SPA with history-mode fallback.
    location / {
        root /usr/share/nginx/html;
        try_files $uri $uri/ /index.html;
    }
