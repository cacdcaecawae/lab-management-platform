# Shared settings for the verify-lab scripts. Sourced, not run.
# Everything here is isolated from the normal dev setup (db "lab", Django :8000, Vite :5173).

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
PY=${PYTHON:-/d/anaconda/conda/envs/lab-platform/python.exe}
CHROME_W=${CHROME_W:-'C:\Program Files\Google\Chrome\Application\chrome.exe'}

BACKEND_PORT=8100
VITE_PORT=5273
CHROME_PORT=9222   # fixed: the chrome-devtools MCP server connects to 127.0.0.1:9222
APP_URL="http://127.0.0.1:$VITE_PORT"

STATE="$REPO/backend/var/verify"             # run state: pids, logs, uploads, chrome profile; removed by cleanup
EVIDENCE="$REPO/backend/var/verify-evidence"  # proof artifacts; never removed by the scripts
# Windows forms for python/chrome. `pwd -W`, not cygpath: a conda cygpath earlier on PATH maps /f/ wrongly.
REPO_W=$(cd "$REPO" && pwd -W)
STATE_W="$REPO_W/backend/var/verify"
EVIDENCE_W="$REPO_W/backend/var/verify-evidence"

check_state_path() {
  [[ ! -L "$STATE" && ! -L "$STATE.finished" ]] || return 1
  "$PY" -c 'import sys
from pathlib import Path
path = Path(sys.argv[1]).resolve()
if path != Path(sys.argv[2]).resolve() / "backend/var/verify":
    sys.exit("Verification directory resolves outside this checkout. Nothing changed.")' "$STATE_W" "$REPO_W"
}

# All worktrees use the same ports. Keep the coprocess pipe open through the handoff.
reserve_ports() {
  local ready
  coproc OWNER { powershell.exe -NoProfile -File "$HERE/owner.ps1" 0 0 0 launch; }
  if ! read -r -t 15 ready <&"${OWNER[0]}" || [[ ${ready%$'\r'} != ready ]]; then
    echo "Could not reserve verification ports or check process ownership. Retry later." >&2
    return 1
  fi
}

lock_run() {
  mkdir "$STATE.lock" 2>/dev/null || { echo "Verification state is busy. Nothing changed." >&2; return 1; }
  trap 'rmdir -- "$STATE.lock"' EXIT
}

create_run() {
  [[ ! -e "$STATE" && ! -L "$STATE" ]] || { echo "Existing run state. No instance started. Do not run cleanup." >&2; return 1; }
  "$PY" -c 'import secrets, sys
from pathlib import Path
state = Path(sys.argv[1])
run = secrets.token_hex(8)
temp = state.with_suffix("." + run)
temp.mkdir()
for flag in ("run", "preparing"):
    (temp / flag).write_bytes((run + "\n").encode("ascii"))
print(f"Cleanup for this run only: bash .claude/skills/verify-lab/scripts/cleanup.sh {run}", flush=True)
temp.rename(state)' "$STATE_W"
}

load_run() {
  local id
  if [[ -L "$STATE" || ! -f "$STATE/run" ]] || ! read -r id <"$STATE/run" || [[ ! $id =~ ^[0-9a-f]{16}$ ]]; then
    echo "No verified run in this checkout. Nothing changed." >&2
    return 1
  fi
  export VERIFY_RUN=$id POSTGRES_DB="lab_verify_$id"
}
export DATA_ROOT="$STATE_W/data"
export DJANGO_CSRF_TRUSTED_ORIGINS="$APP_URL,http://localhost:$VITE_PORT"
export VITE_BACKEND="http://127.0.0.1:$BACKEND_PORT"

# A Windows TCP listener has remote port zero. The state text is localized.
# No early `exit` in awk: closing the pipe early can SIGPIPE netstat and, under pipefail, abort the caller silently.
port_owner() { netstat -ano | awk -v p=":$1" '$1=="TCP" && $2 ~ p"$" && $3 ~ /:0$/ && !found {print $NF; found=1}'; }

# A listener may be a child of the cmd.exe started by launch.sh. Never kill by port.
verify_process() {
  local name=$1 owner=$2 pid ticks
  if [[ ! -f "$STATE/$name.winpid" ]]; then
    [[ -z "$owner" && ! -f "$STATE/$name.port-pid" ]]
    return
  fi
  read -r pid ticks <"$STATE/$name.winpid" || return 1
  [[ $pid =~ ^[1-9][0-9]*$ && $ticks =~ ^[0-9]+$ ]] || return 1
  if [[ -n "$owner" && -f "$STATE/$name.port-pid" ]]; then
    [[ $(cat "$STATE/$name.port-pid") == "$owner" ]] || return 1
  fi
  powershell.exe -NoProfile -File "$HERE/owner.ps1" "$pid" "$ticks" "${owner:-0}" "${3:-check}"
}

# Run Python inside Django against this run's database.
dj() { (cd "$REPO/backend" && "$PY" manage.py shell -c "$1"); }

verify_database() {
  (cd "$REPO/backend" && POSTGRES_DB=postgres VERIFY_ACTION="$1" VERIFY_STATE="$STATE_W" \
    "$PY" manage.py shell -c "import runpy; runpy.run_path('../.claude/skills/verify-lab/scripts/database.py')")
}
