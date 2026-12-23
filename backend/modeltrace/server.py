"""ModelTrace for the backend only: no internet, keys or accounts here. Upstream code runs in a child process."""
import json
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread

from fetch import versions

WORKER = str(Path(__file__).with_name("worker.py"))
LIMIT = 256 * 1024
running = Lock()
active = None  # (directory, {date, models})
rejected = set()


def run(directory, job):
    with running:
        done = subprocess.run([sys.executable, "-I", "-B", WORKER, str(directory)], input=json.dumps(job),
                              capture_output=True, encoding="utf-8", errors="replace", timeout=90, env={"OPENBLAS_NUM_THREADS": "1"})
    if done.returncode:
        raise RuntimeError(done.stderr.strip()[-300:])
    return json.loads(done.stdout)


def refresh():
    global active
    for directory in versions():
        if active and directory == active[0]:
            return
        if directory.name in rejected:
            continue
        try:
            models = run(directory, {"do": "selftest"})["models"]
            active = directory, {"date": json.loads((directory / "version.json").read_text())["date"], "models": models}
            print("ModelTrace now", directory.name[:8], flush=True)
            return
        except Exception as error:  # A bad version is skipped until the container restarts.
            rejected.add(directory.name)
            print("ModelTrace", directory.name[:8], "not used:", error, flush=True)


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200, active[1]) if active else self.reply(503, {})

    def do_POST(self):
        size = int(self.headers.get("Content-Length", 0))
        if not active or size > LIMIT:
            return self.reply(503 if not active else 413, {})
        try:
            self.reply(200, run(active[0], json.loads(self.rfile.read(size))))
        except Exception as error:
            print("job failed:", type(error).__name__, flush=True)
            self.reply(422, {})

    def log_message(self, *args):
        pass


def watch():
    while True:
        try:
            refresh()
        except Exception as error:
            print("refresh failed:", type(error).__name__, flush=True)
        time.sleep(60)


if __name__ == "__main__":
    Thread(target=watch, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8095), Handler).serve_forever()
