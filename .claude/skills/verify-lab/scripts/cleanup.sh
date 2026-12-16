#!/usr/bin/env bash
# Usage: bash .claude/skills/verify-lab/scripts/cleanup.sh <run id printed by launch.sh>
set -euo pipefail
source "$(dirname "$0")/env.sh"
lock_run
load_run
[[ $# == 1 && $1 == "$VERIFY_RUN" ]] || { echo "Expected this launch's run id. Nothing changed." >&2; exit 1; }
[[ "$(cd "$STATE" && pwd -P)" == "$(cd "$REPO" && pwd -P)/backend/var/verify" ]] || exit 1

if [[ -f "$STATE/database.json" ]]; then
  verify_database check >/dev/null
elif compgen -G "$STATE/*.winpid" >/dev/null; then
  echo "Missing database identity. Nothing changed." >&2
  exit 1
fi

# Check all three before stopping any. Recheck immediately before each stop.
for action in check stop; do
  for pair in chrome:$CHROME_PORT vite:$VITE_PORT backend:$BACKEND_PORT; do
    name=${pair%%:*}
    owner=$(port_owner "${pair##*:}")
    verify_process "$name" "$owner" "$action" || { echo "Cannot verify $name. Cleanup aborted." >&2; exit 1; }
  done
done
for port in "$BACKEND_PORT" "$VITE_PORT" "$CHROME_PORT"; do
  [[ -z $(port_owner "$port") ]] || { echo "Port $port still occupied. Keeping database." >&2; exit 1; }
done
if [[ -f "$STATE/database.json" ]]; then
  verify_database drop >/dev/null
  echo "dropped database $POSTGRES_DB"
fi
[[ $(cat "$STATE/run") == "$VERIFY_RUN" ]] || exit 1
rm -rf -- "$STATE"
echo "evidence kept in $EVIDENCE_W"
