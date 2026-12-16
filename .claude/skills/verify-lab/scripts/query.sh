#!/usr/bin/env bash
# Read stored state from this run's database, for side-effect proof.
# Usage: .claude/skills/verify-lab/scripts/query.sh '<python run inside Django shell>'
# Example: query.sh 'from datasets.models import DataFile; print(list(DataFile.objects.values_list("name", "sha256")))'
set -euo pipefail
source "$(dirname "$0")/env.sh"
check_state_path
load_run
verify_database check >/dev/null
dj "$1"
