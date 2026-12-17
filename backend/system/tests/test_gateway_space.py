import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from django.utils import timezone

from system.gateway_space import DAY, gateway_space

from .test_backup_status import URL, record, status


@pytest.fixture
def report(settings, tmp_path):
    settings.PHASE_CODEX_HELPER = tmp_path / "helper"
    return tmp_path / "gateway-space"


def test_low_space_is_ops_only_and_independent_of_uploads(api, ops, manager, advisor, student_a, other_manager, report):
    record("backup", "ok")
    assert status(api, ops)["gateway"] is None
    for person in (None, student_a, manager, advisor, other_manager):
        assert api(person).get(URL).status_code == 403
    now = int(time.time())
    report.write_text(f"{now} 9 20 100\n")
    assert not status(api, ops)["attention"]
    report.write_text(f"{now} 9 19 100\n")
    data = status(api, ops)
    assert data["attention"] and not data["disk_low"]
    assert data["gateway"]["state"] == "low" and data["gateway"]["days_left"] is None
    report.write_text(f"{now - 27 * 3600} 9 55 100\n")
    data = status(api, ops)
    assert data["attention"] and data["gateway"]["state"] == "stale"
    report.write_bytes(b"private\n" * 200)
    response = api(ops).get(URL)
    assert response.data["gateway"] == {"state": "invalid"} and response.data["attention"]
    assert b"private" not in response.content


def test_weekly_estimate_uses_the_faster_growth_and_requires_a_full_week(report):
    now = timezone.now()
    stamp = int(now.timestamp())
    samples = [[stamp - i * DAY, 100 - i * 10, 300, 1000] for i in reversed(range(8))]

    def read(rows):
        report.write_text("\n".join(" ".join(map(str, row)) for row in rows))
        return gateway_space(now)

    assert read(samples)["days_left"] == 30 and read(samples)["state"] == "ok"
    samples[-1][1] += 1
    assert read(samples)["days_left"] == 29 and read(samples)["state"] == "low"
    samples[0][2] = 440
    assert read(samples)["days_left"] == 15
    assert read(samples[1:])["days_left"] is None
    assert read(samples[:-1] + [samples[-2]]) == {"state": "invalid"}
    assert read([[stamp + 600, 100, 300, 1000]]) == {"state": "invalid"}
    assert read([[stamp, 200, 1001, 1000]]) == {"state": "invalid"}
    samples[0][0] -= DAY
    assert read(samples)["days_left"] is None
    samples[0][0] += DAY
    samples[0][3] *= 2
    assert read(samples)["days_left"] is None
    samples[0][3] //= 2
    samples[3][1] = 0
    assert read(samples)["days_left"] is None


@pytest.mark.skipif(sys.platform != "linux", reason="Linux host with GNU stat")
def test_script_only_measures_and_receives_one_numeric_sample(tmp_path):
    dest = tmp_path / "run" / "codex"
    dest.mkdir(parents=True)
    script = tmp_path / "scripts" / "gateway-space.sh"
    script.parent.mkdir()
    shutil.copyfile(Path(__file__).resolve().parents[3] / "scripts" / script.name, script)
    ledger = tmp_path / "a ledger.jsonl"
    ledger.write_bytes(b"private")
    state = dest / "gateway-space"

    def run(*args, payload=None, ok=True):
        result = subprocess.run(["bash", script, *args], input=payload, capture_output=True)
        assert (result.returncode == 0) == ok, result.stderr
        return result.stdout

    sample = run("--sample", ledger)
    assert not state.exists() and b"private" not in sample
    stamp, size, free, total = map(int, sample.split())
    assert size == 7 and 0 <= free <= total
    state.write_text("".join(f"{stamp - i * DAY} 1 90 100\n" for i in reversed(range(1, 12))))
    run("--receive", payload=sample)
    assert len(state.read_bytes().splitlines()) == 8 and state.read_bytes().endswith(sample)
    run(ledger)
    last = state.read_bytes()
    assert len(last.splitlines()) == 8 and ledger.read_bytes() == b"private"
    run("--receive", payload=sample * 2, ok=False)
    run("--receive", payload=b"unexpected\n", ok=False)
    run("--receive", payload=b"1000000000 1 55 100\n", ok=False)
    run(tmp_path / "missing", ok=False)
    run(state, ok=False)
    assert state.read_bytes() == last
