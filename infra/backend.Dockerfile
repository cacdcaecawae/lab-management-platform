# Build context: repository root.
FROM python:3.12-slim AS backend

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ .
RUN useradd --create-home --uid 1000 app && mkdir -p /app/var/static /data /trace && chown -R app /app/var /data /trace
USER app

EXPOSE 8000 8091 8092
# Single-instance deployment: apply migrations and collect static files on start.
CMD ["sh", "-c", "mkdir -p \"${FILE_UPLOAD_TEMP_DIR:-/data/tmp}\" && { [ -n \"${LAB_NAS_STORAGE_ID:-}\" ] || mkdir -p /data/files; } && python manage.py migrate --noinput && python manage.py collectstatic --noinput && exec python -m config.production"]

FROM backend AS release
COPY --chmod=0444 var/PhaseCodex.exe /app/PhaseCodex.exe
RUN DJANGO_DEBUG=1 python manage.py shell -c "from codex_access.views import windows_available; assert windows_available()"

FROM release AS release-mac
COPY --chmod=0444 var/PhaseCodex.zip /app/PhaseCodex.zip
RUN DJANGO_DEBUG=1 python manage.py shell -c "from codex_access.views import mac_available; assert mac_available()"

# Local Compose builds need only the source checkout.
FROM backend AS local
