#!/usr/bin/env bash
# Start a fresh, isolated verification instance:
#   new per-run database -> Django :8100 -> Vite :5273 -> headless Chrome :9222.
# Refuses to start if any of those ports is already taken: never drive an instance this run did not start.
# Usage: bash .claude/skills/verify-lab/scripts/launch.sh
set -euo pipefail
source "$(dirname "$0")/env.sh"

# All worktrees use the same ports. Test the PowerShell helper before allocating anything.
coproc OWNER { powershell.exe -NoProfile -File "$HERE/owner.ps1" 0 0 0 launch; }
if ! read -r -t 15 ready <&"${OWNER[0]}" || [[ ${ready%$'\r'} != ready ]]; then
  echo "Could not reserve verification ports or check process ownership. No instance started." >&2
  exit 1
fi

for port in $BACKEND_PORT $VITE_PORT $CHROME_PORT; do
  owner=$(port_owner "$port")
  if [ -n "$owner" ]; then
    echo "Port $port is in use by PID $owner. No instance started. Do not run cleanup." >&2
    exit 1
  fi
done

check_state_path
run=$("$PY" -c 'import secrets; print(secrets.token_hex(8))' | tr -d '\r')
mkdir -p "$EVIDENCE"
lock_run
[[ ! -e "$STATE.finished" ]] || { echo "Previous cleanup incomplete. No instance started." >&2; exit 1; }
mkdir "$STATE" || { echo "Existing run state. No instance started. Do not run cleanup." >&2; exit 1; }
echo "$run" >"$STATE/run"
load_run
echo "$VERIFY_RUN" >"$STATE/preparing"
echo "Cleanup for this run only: bash .claude/skills/verify-lab/scripts/cleanup.sh $VERIFY_RUN"
mkdir "$STATE/data" "$STATE/files"

echo "== database $POSTGRES_DB: create, migrate, seed"
verify_database create >/dev/null
(cd "$REPO/backend" && "$PY" manage.py migrate --noinput >"$STATE/migrate.log")
SEED="$REPO_W/.claude/skills/verify-lab/scripts/seed.py" dj "import os; exec(open(os.environ['SEED'], encoding='utf-8').read())" | tail -1

# Upload fixtures with known content; their SHA256 is written next to them for comparison.
printf 't,amp\n0,0.00\n1,0.42\n2,0.31\n' >"$STATE/files/wave_001.csv"
printf 't,amp\n0,0.00\n1,0.57\n2,0.12\n' >"$STATE/files/wave_002.csv"
# 1x1 PNG for the equipment usage-report photo
printf '%s' 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==' | base64 -d >"$STATE/files/photo.png"
# one-page PDF for procurement attachments (quotes, invoices)
printf '%s\n' '%PDF-1.4' '1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj' '2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj' \
  '3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]>>endobj' 'trailer<</Root 1 0 R>>' '%%EOF' >"$STATE/files/quote.pdf"
# stand-in for meeting slides: the server keeps any file type and never opens it
printf 'PK slides\n' >"$STATE/files/slides.pptx"
(cd "$STATE/files" && sha256sum wave_*.csv photo.png quote.pdf slides.pptx >SHA256SUMS)

# spawn <name> <windows workdir> <windows exe> <argument string>
# Starts the process detached through Start-Process (ShellExecute). A child started with `&` would inherit this
# shell's stdout pipe on Windows, and the caller (e.g. an agent's Bash tool) would never return.
# Records the Windows PID of the process-tree root; cleanup.sh kills that tree.
spawn() {
  local identity
  identity=$(powershell.exe -NoProfile -Command \
    "\$p=Start-Process -FilePath '$3' -ArgumentList '$4' -WorkingDirectory '$2' -WindowStyle Hidden -PassThru -ErrorAction Stop; \
      Write-Output (\$p.Id.ToString() + ' ' + \$p.StartTime.ToUniversalTime().Ticks)" \
    | tr -d '\r') || { echo "Could not start $1." >&2; return 1; }
  printf '%s\n' "$identity" >"$STATE/$1.winpid"
}
# wait_for <name> <port> <url>: poll until the URL answers 2xx (csrf/ is 204), then record which PID owns the port.
wait_for() {
  local owner
  for _ in $(seq 120); do
    if [[ "$(curl -s -o /dev/null -w '%{http_code}' "$3")" == 2* ]]; then
      owner=$(port_owner "$2")
      [[ -n "$owner" ]] && verify_process "$1" "$owner" || { echo "Cannot verify $1 owner." >&2; exit 1; }
      echo "$owner" >"$STATE/$1.port-pid"
      return 0
    fi
    sleep 0.5
  done
  echo "$1 did not become ready at $3" >&2
  tail -20 "$STATE/$1.log" >&2 2>/dev/null
  exit 1
}
PY_W=$(cd "$(dirname "$PY")" && pwd -W)/$(basename "$PY")
PY_W=${PY_W//\//\\}   # cmd.exe needs backslashes

echo "== Django :$BACKEND_PORT"
rm "$STATE/preparing"
spawn backend "$REPO_W/backend" cmd.exe \
  "/c $PY_W manage.py runserver 127.0.0.1:$BACKEND_PORT --noreload > var\\verify\\backend.log 2>&1"
wait_for backend "$BACKEND_PORT" "http://127.0.0.1:$BACKEND_PORT/api/auth/csrf/"

echo "== Vite :$VITE_PORT"
spawn vite "$REPO_W/frontend" cmd.exe \
  "/c node node_modules\\vite\\bin\\vite.js --host 127.0.0.1 --port $VITE_PORT --strictPort > ..\\backend\\var\\verify\\vite.log 2>&1"
wait_for vite "$VITE_PORT" "$APP_URL/api/auth/csrf/"   # through the Vite proxy, so both hops work
wait_for vite "$VITE_PORT" "$APP_URL/login"

echo "== headless Chrome :$CHROME_PORT"
spawn chrome "$STATE_W" "$CHROME_W" "--headless=new --remote-debugging-port=$CHROME_PORT \
--user-data-dir=$STATE_W/chrome-profile --no-first-run --no-default-browser-check --window-size=1440,960 about:blank"
wait_for chrome "$CHROME_PORT" "http://127.0.0.1:$CHROME_PORT/json/version"

echo
echo "READY  app: $APP_URL   accounts: s_a s_b s_new mgr adv x_mgr ops / Verify-2026!"
echo "upload fixtures: $STATE_W/files"
echo "evidence root:   $EVIDENCE_W"
