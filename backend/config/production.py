"""The backend container is the unit stopped by backup, update and restore."""
import signal
import subprocess
import sys
import time
from http.client import HTTPConnection
from pathlib import Path

HEARTBEAT = Path("var/monitor_ai.heartbeat")
COMMANDS = {"monitor_ai": ["--heartbeat", str(HEARTBEAT)], "relay_devices": [],
            "process_packages": []}


def check():
    from websockets.sync.client import connect

    # run_due can spend 30s on an enabled probe, then sleeps 20s. Never probe the model here.
    if not HEARTBEAT.is_file() or not 0 <= time.time() - HEARTBEAT.stat().st_mtime < 90:
        sys.exit("monitor_ai heartbeat missing or expired")
    # An upgrade on a path without a device ID exercises the relay loop without authenticating a user.
    with connect("ws://127.0.0.1:8091/", proxy=None, open_timeout=2, close_timeout=1):
        pass
    site = HTTPConnection("127.0.0.1", 8000, timeout=2)
    try:
        site.request("GET", "/api/auth/csrf/")
        if site.getresponse().status != 204:
            sys.exit("Django health check failed")
    finally:
        site.close()


def serve():
    stopping = False

    def stop(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    web = subprocess.Popen(["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000",
                            "--worker-class", "gthread", "--workers", "3", "--threads", "8",
                            "--timeout", "120", "--access-logfile", "-"])
    workers = {}
    retry_at = {}
    try:
        while not stopping and web.poll() is None:
            for name, options in COMMANDS.items():
                worker = workers.get(name)
                if worker is not None:
                    if worker.poll() is None:
                        continue
                    reason = worker.returncode
                    del workers[name]
                elif time.monotonic() >= retry_at.get(name, 0):
                    try:
                        if name == "monitor_ai":
                            HEARTBEAT.unlink(missing_ok=True)
                        workers[name] = subprocess.Popen([sys.executable, "manage.py", name, *options])
                        continue
                    except OSError as exc:
                        reason = type(exc).__name__
                else:
                    continue
                print(f"{name} stopped ({reason}), restarting in 2s", file=sys.stderr)
                retry_at[name] = time.monotonic() + 2
            time.sleep(0.5)
        if stopping:
            return 0
        return web.returncode if web.returncode >= 0 else 128 - web.returncode
    finally:
        # A planned stop must never restart either writer during a backup.
        for child in (web, *workers.values()):
            child.terminate()
        for child in workers.values():
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:  # A stuck worker must not block recovery after Gunicorn exits.
                child.kill()
                child.wait()
        web.wait()


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        check()
    else:
        sys.exit(serve())
