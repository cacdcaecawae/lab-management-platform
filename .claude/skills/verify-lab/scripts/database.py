"""Executed by manage.py shell against postgres. Only this launch's new database can be removed."""
import json
import os
import re
from pathlib import Path

from django.db import connection

state = Path(os.environ["VERIFY_STATE"])
run = os.environ["VERIFY_RUN"]
if not re.fullmatch("[0-9a-f]{16}", run) or (state / "run").read_text().strip() != run:
    raise SystemExit("Missing or mismatched verification run")
name = "lab_verify_" + run
marker = state / "database.json"
action = os.environ["VERIFY_ACTION"]
target = [str(connection.settings_dict[k]) for k in ("HOST", "PORT", "USER")]
with connection.cursor() as cursor:
    if action == "create":
        cursor.execute(f'CREATE DATABASE "{name}"')
    cursor.execute("SELECT oid FROM pg_database WHERE datname = %s", [name])
    row = cursor.fetchone()
    if not row:
        raise SystemExit("Verification database not found on this server")
    identity = [name, *target, row[0]]
    if action == "create":
        marker.write_text(json.dumps(identity), encoding="utf-8")
    elif json.loads(marker.read_text(encoding="utf-8")) != identity:
        raise SystemExit("This is not the database created by this run. Check the original DB settings.")
    elif action == "drop":
        cursor.execute(f'DROP DATABASE "{name}"')
        marker.unlink()
