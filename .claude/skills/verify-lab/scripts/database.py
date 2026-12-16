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
target = [name, *(str(connection.settings_dict[k]) for k in ("HOST", "PORT", "USER"))]


def record(oid, phase):
    temp = marker.with_suffix(".tmp")
    temp.write_text(json.dumps([*target, oid, phase]), encoding="utf-8")
    temp.replace(marker)


with connection.cursor() as cursor:
    # CREATE DATABASE can outlive a disconnected launcher. This manage.py process owns one DB session.
    cursor.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", [name])
    if not cursor.fetchone()[0]:
        raise SystemExit("Database operation still in progress. Retry when it finishes.")
    # A different cluster can reuse the same endpoint, database name and OID.
    cursor.execute("SELECT has_function_privilege('pg_catalog.pg_control_system()', 'EXECUTE')")
    if cursor.fetchone()[0]:
        cursor.execute("SELECT system_identifier FROM pg_catalog.pg_control_system()")
        target.append(f"cluster:{cursor.fetchone()[0]}")
    else:
        cursor.execute("SELECT extract(epoch FROM pg_postmaster_start_time())")
        target.append(f"started:{cursor.fetchone()[0]}")
    if action == "create":
        if marker.exists():
            raise SystemExit("Verification database state already exists")
        record(None, "creating")
        cursor.execute(f'CREATE DATABASE "{name}"')
    cursor.execute("SELECT oid FROM pg_database WHERE datname = %s", [name])
    row = cursor.fetchone()
    saved = json.loads(marker.read_text(encoding="utf-8"))
    if action == "create" and row:
        record(row[0], "ready")
    elif saved[:-2] != target:
        raise SystemExit("Check the original verification DB settings and PostgreSQL instance.")
    elif not row:
        if action not in ("cleanup", "drop") or saved[-1] not in ("creating", "dropping"):
            raise SystemExit("Verification database not found on this server")
    elif saved[-2] != row[0]:
        raise SystemExit("Cannot verify database ownership. Keep the run state and check its OID.")
    elif action == "drop":
        record(row[0], "dropping")
        cursor.execute(f'DROP DATABASE "{name}"')
    elif action == "check" and saved[-1] == "dropping":
        raise SystemExit("Cleanup already started")
