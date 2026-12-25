import os
import signal
import subprocess
from unittest.mock import Mock

import pytest

from config import production


@pytest.mark.parametrize("stop_site", [False, True])
def test_only_exited_worker_restarts_and_shutdown_reaps_everyone(monkeypatch, tmp_path, stop_site):
    web, monitor, relay, packages, replacement = [Mock() for _ in range(5)]
    for child in (web, monitor, relay, packages, replacement):
        child.poll.return_value = None
    monitor.poll.return_value = monitor.returncode = 1
    relay.wait.side_effect = [subprocess.TimeoutExpired("relay", 2), 0]
    launch = Mock(side_effect=[web, monitor, relay, packages, replacement])
    signals = {}
    clock = Mock()
    now = 0

    def advance(seconds):
        nonlocal now
        now += seconds
        assert now < 10
        if launch.call_count == 5:
            assert now >= 2
            if stop_site:
                signals[signal.SIGTERM](signal.SIGTERM, None)
            else:
                web.poll.return_value = web.returncode = 4

    clock.sleep.side_effect = advance
    clock.monotonic.side_effect = lambda: now
    monkeypatch.setattr(production, "time", clock)
    monkeypatch.setattr(production, "HEARTBEAT", tmp_path / "monitor")
    monkeypatch.setattr(signal, "signal", signals.__setitem__)
    monkeypatch.setattr(subprocess, "Popen", launch)
    assert production.serve() == (0 if stop_site else 4)
    assert [call.args[0][2] for call in launch.call_args_list[1:]] == [
        "monitor_ai", "relay_devices", "process_packages", "monitor_ai"]
    for child in (web, relay, packages, replacement):
        child.terminate.assert_called_once()
        child.wait.assert_called()
    relay.kill.assert_called_once()


def test_container_check_requires_a_recent_monitor_round(monkeypatch, tmp_path):
    heartbeat = tmp_path / "heartbeat"
    monkeypatch.setattr(production, "HEARTBEAT", heartbeat)
    with pytest.raises(SystemExit, match="monitor_ai"):
        production.check()
    heartbeat.touch()
    os.utime(heartbeat, (1, 1))
    with pytest.raises(SystemExit, match="monitor_ai"):
        production.check()
