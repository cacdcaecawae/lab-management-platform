"""Keeps the latest ModelTrace on a shared volume. Has internet access, never runs what it downloads."""
import io
import json
import os
import re
import shutil
import tarfile
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(os.environ.get("MODELTRACE_ROOT", "/trace"))
REPO = "xqy2006/ModelTrace"
DATA = {"data/unified_bank.json", "data/gpt_reference.jsonl"}
LIMIT = 64 * 1024**2
KEEP = 5  # shortcut: the last good version is lost after five bad ones in a row, pin one when that happens


def get(url):
    with urlopen(Request(url, headers={"User-Agent": "model-check"}), timeout=60) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("too large")
    return data


def unpack(archive, target):
    """Only the root's Python files and two data files, by content: no links, modes or paths from the archive."""
    left = LIMIT
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for item in tar:
            name = item.name.partition("/")[2]
            if not item.isfile() or not (name in DATA or re.fullmatch(r"\w+\.py", name)):
                continue
            left -= item.size
            if left < 0:
                raise ValueError("too large")
            path = target / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(tar.extractfile(item).read())


def update(root=ROOT):
    commit = json.loads(get(f"https://api.github.com/repos/{REPO}/commits/HEAD"))
    sha, date = commit["sha"], commit["commit"]["committer"]["date"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("bad commit")
    if (root / sha).exists():
        return
    temp = root / "download"
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)
    unpack(get(f"https://codeload.github.com/{REPO}/tar.gz/{sha}"), temp)
    (temp / "version.json").write_text(json.dumps({"date": date, "fetched": time.time()}))
    temp.rename(root / sha)
    for old in versions(root)[KEEP:]:
        shutil.rmtree(old, ignore_errors=True)


def versions(root=ROOT):
    """Complete downloads, newest first."""
    return sorted((p.parent for p in root.glob("*/version.json") if len(p.parent.name) == 40),
                  key=lambda p: json.loads((p / "version.json").read_text())["fetched"], reverse=True)


if __name__ == "__main__":
    while True:
        try:
            update()
            wait = 24 * 3600
        except Exception as error:  # GitHub out of reach or changed: keep what is there.
            print("ModelTrace update failed:", type(error).__name__, flush=True)
            wait = 1800
        time.sleep(wait)
