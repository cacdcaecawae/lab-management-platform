#!/usr/bin/env bash
# Usage: bash .claude/skills/verify-lab/scripts/cleanup.sh <run id printed by launch.sh>
set -euo pipefail
source "$(dirname "$0")/env.sh"
[[ $# == 1 && $1 =~ ^[0-9a-f]{16}$ ]] || { echo "Expected this launch's run id. Nothing changed." >&2; exit 1; }
check_state_path
lock_run

mark_complete() {
  local temp
  temp=$(mktemp "$STATE/.marker.XXXXXXXX")
  echo "$VERIFY_RUN" >"$temp"
  mv -T -- "$temp" "$1"
}

remove_files() {
  [[ $(cat "$STATE.finished") == "$1" ]] || exit 1
  [[ ! -f "$STATE/run" || $(cat "$STATE/run") == "$1" ]] || exit 1
  rm -rf -- "$STATE" || { echo "File still locked. Retry this same cleanup command." >&2; exit 1; }
  rm -- "$STATE.finished"
  echo "evidence kept in $EVIDENCE_W"
}
if [[ -f "$STATE.finished" ]]; then
  remove_files "$1"
  exit 0
fi
load_run
[[ $1 == "$VERIFY_RUN" ]] || { echo "Wrong run id. Nothing changed." >&2; exit 1; }

if [[ -f "$STATE/database.json" ]]; then
  verify_database cleanup >/dev/null
elif compgen -G "$STATE/*.winpid" >/dev/null; then
  echo "Missing database identity. Nothing changed." >&2
  exit 1
fi

# Another checkout may have acquired all three ports after our migration failed.
if [[ -f "$STATE/released" ]]; then
  [[ $(cat "$STATE/released") == "$VERIFY_RUN" ]] || exit 1
elif [[ -f "$STATE/preparing" ]]; then
  [[ $(cat "$STATE/preparing") == "$VERIFY_RUN" ]] || exit 1
  if compgen -G "$STATE/*.winpid" >/dev/null || compgen -G "$STATE/*.port-pid" >/dev/null; then exit 1; fi
else
  reserve_ports
  # Check all three before stopping any. Recheck immediately before each stop.
  for action in check stop; do
    for pair in chrome:$CHROME_PORT vite:$VITE_PORT backend:$BACKEND_PORT; do
      name=${pair%%:*}
      owner=$(port_owner "${pair##*:}")
      verify_process "$name" "$owner" "$action" || { echo "Cannot verify $name. Cleanup aborted." >&2; exit 1; }
    done
  done
  for port in "$BACKEND_PORT" "$VITE_PORT" "$CHROME_PORT"; do
    owner=$(port_owner "$port")
    [[ -z "$owner" ]] || { echo "Port $port still occupied. Keeping database." >&2; exit 1; }
  done
  mark_complete "$STATE/released"
fi
if [[ -f "$STATE/database.json" ]]; then
  verify_database drop >/dev/null
  echo "dropped database $POSTGRES_DB"
fi
[[ $(cat "$STATE/run") == "$VERIFY_RUN" ]] || exit 1
mark_complete "$STATE.finished"
remove_files "$VERIFY_RUN"
