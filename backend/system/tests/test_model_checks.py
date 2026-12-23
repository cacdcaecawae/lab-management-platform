import json
import secrets
import sys
import tarfile
from contextlib import contextmanager
from datetime import timedelta
from io import BytesIO
from pathlib import Path

import pytest
from django.utils import timezone

from core import ai_gateway, ai_service
from core.models import ModuleSettings
from system import model_checks
from system.models import ModelCheck

URL = "/api/system/ai/model-checks/"
MODEL = "codex/gpt-6.3-astra"
OFF = {"provider": "codex", "kind": "account", "pin": "codex/aa11", "user": "one@example.com", "on": False}


def sse(*items):
    return "".join(f"data: {json.dumps(i)}\n\n" for i in items).encode()


@pytest.fixture
def world(monkeypatch, settings):
    """The gateway and ModelTrace, and every request sent to them."""
    settings.MODELTRACE_URL = "http://modeltrace.invalid"
    service = ai_service.Service(url=ai_service.LOCAL, models=[MODEL, "codex/unlisted", "other/gpt-6.3-astra"], groups=[],
                                 search=False, handoff_groups=[], pool="", web_key=secrets.token_hex(), admin_key=secrets.token_hex())
    ModuleSettings.objects.update_or_create(pk=1, defaults={"ai": service.encrypted()})
    state = {
        "calls": [], "library": 200, "accounts": [OFF, {**OFF, "kind": "key", "pin": "codex/key"}],
        "found": {"accepted": "gpt-5.6-luna", "used": 3, "top": [["gpt-5.6-luna", 99]]},
        "answer": sse({"type": "response.output_text.delta", "delta": "7, 12"}, {"type": "response.completed", "response": {}}),
    }

    @contextmanager
    def fake(url, data, content_type, key=None, managed=False, seconds=None, account=None):
        body = json.loads(data) if data else None
        state["calls"].append((url, key, body, account))
        if url.startswith("http://modeltrace"):
            assert not key and not account  # upstream code never sees a credential or an account
            reply = {"date": "2026-12-22T03:47:45Z", "models": ["gpt-6.3-astra", "gpt-5.6-luna"]}
            if body and body["do"] == "challenges":
                reply = {"challenges": [{"prompt": f"numbers {n}", "expected_count": 320} for n in range(3)]}
            elif body:
                reply = state["found"]
            stream = BytesIO(json.dumps(reply).encode())
            stream.status = state["library"]
        else:
            stream = BytesIO(state["answer"] if body else json.dumps({"data": state["accounts"]}).encode())
            stream.status = 200
        yield stream

    monkeypatch.setattr(ai_gateway, "exchange", fake)

    class Inline:  # the same work, before the response and in the test's transaction
        def __init__(self, target, args, daemon):
            self.start = lambda: target(*args)

    class Pool:
        def __init__(self, size): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def submit(self, fn, *args):
            from concurrent.futures import Future
            task = Future()
            task.set_result(fn(*args))
            return task

    monkeypatch.setattr(model_checks, "Thread", Inline)
    monkeypatch.setattr(model_checks, "ThreadPoolExecutor", Pool)
    monkeypatch.setattr(model_checks, "close_old_connections", lambda: None)
    state["service"] = service
    return state


def begin(site, **patch):
    return site.post(URL, {"revision": 0, "account": OFF["pin"], "model": MODEL, "confirm": True, **patch}, format="json", secure=True)


def test_page_lists_switched_off_accounts_and_only_models_both_sides_know(api, ops, world):
    page = api(ops).get(URL, secure=True).data
    assert page["library"] == "2026-12-22T03:47:45Z"
    assert page["accounts"] == [{"id": "codex/aa11", "name": "one@example.com", "on": False, "models": [MODEL]}]
    assert all(body is None for _, _, body, _ in world["calls"])  # opening the page asks no model
    world["calls"].clear()
    assert api(ops).get(URL, {"checks": 1}, secure=True).data == {"checks": []} and not world["calls"]


def test_a_check_asks_the_chosen_account_three_times_and_names_another_model(api, ops, world):
    result = begin(api(ops))
    assert result.status_code == 201
    row = result.data["checks"][0]
    assert (row["status"], row["verdict"], row["answered"], row["top"]) == ("done", "diff", 3, [["gpt-5.6-luna", 99]])
    asked = [c for c in world["calls"] if c[0].endswith("/responses")]
    assert len(asked) == 3
    assert all(c[1] == world["service"].web_key and c[2]["model"] == MODEL and c[3] == OFF["pin"] for c in asked)
    assert "example.com" not in json.dumps(list(ModelCheck.objects.values("account", "model", "top", "error")))


@pytest.mark.parametrize("found,verdict", [
    ({"accepted": "gpt-6.3-astra", "used": 3, "top": []}, "same"),
    ({"accepted": None, "used": 3, "top": []}, "unsure"),
    ({"accepted": "gpt-5.6-luna", "used": 1, "top": []}, "unsure"),
])
def test_verdict(api, ops, world, found, verdict):
    world["found"] = found
    assert begin(api(ops)).data["checks"][0]["verdict"] == verdict


def test_refusals_and_broken_analysis_fail_the_check_without_a_verdict(api, ops, world):
    world["answer"] = sse({"type": "response.failed", "response": {"error": {"message": "violating our usage policy"}}})
    row = begin(api(ops)).data["checks"][0]
    assert (row["status"], row["error"], row["verdict"]) == ("failed", "flagged", "")
    world["answer"], world["found"] = sse({"type": "response.output_text.delta", "delta": "7"}, {"type": "response.completed"}), {}
    row = begin(api(ops)).data["checks"][0]
    assert (row["status"], row["error"]) == ("failed", "trace")


def test_nothing_is_asked_without_consent_a_known_choice_or_while_one_runs(api, ops, manager, world):
    site = api(ops)
    for patch in ({"confirm": False}, {"account": "codex/other"}, {"model": "codex/unlisted"}):
        assert begin(site, **patch).status_code == 400
    assert begin(site, revision=9).status_code == 409
    running = ModelCheck.objects.create(account="codex/bb22", model=MODEL)
    assert begin(site).status_code == 409
    assert not any(c[0].endswith("/responses") for c in world["calls"])
    assert api(manager).get(URL, secure=True).status_code == 403 and begin(api(manager)).status_code == 403
    # Its process died with a restart: shown as interrupted, and the next one may start.
    ModelCheck.objects.filter(pk=running.pk).update(started_at=timezone.now() - timedelta(minutes=7))
    assert site.get(URL, {"checks": 1}, secure=True).data["checks"][0]["error"] == "interrupted"
    assert begin(site).status_code == 201


def test_settings_saved_while_the_gateway_is_asked_stop_the_check(api, ops, world, monkeypatch):
    accounts = model_checks.accounts

    def slow(*args):
        ModuleSettings.objects.filter(pk=1).update(revision=1)
        return accounts(*args)

    monkeypatch.setattr(model_checks, "accounts", slow)
    assert begin(api(ops)).status_code == 409
    assert not ModelCheck.objects.exists() and not any(c[0].endswith("/responses") for c in world["calls"])


def test_missing_modeltrace_or_gateway_leaves_an_empty_page(api, ops, world, settings):
    world["library"] = 503
    page = api(ops).get(URL, secure=True).data
    assert page["library"] is None and page["accounts"] == []
    assert begin(api(ops)).status_code == 400
    world["library"], world["accounts"] = 200, [{"kind": "account"}]
    assert api(ops).get(URL, secure=True).data["accounts"] is None
    settings.MODELTRACE_URL = ""
    assert api(ops).get(URL, secure=True).data == {"configured": False}


# ---- backend/modeltrace: the downloader and the isolated runner ----

HOME = Path(__file__).resolve().parents[2] / "modeltrace"
UPSTREAM = '''
import json
print("noise")
def load_bank(path): return json.loads(path.read_text())
def generate_challenges(n): return [{"prompt": "p", "expected_count": 320, "id": "x"}] * n
def analyze_global_outputs(rows, bank):
    if not any(r["text"] in ("m0", "m1", "m2", "m3", "m4", "m5") for r in rows): raise ValueError("no usable answer")
    name = rows[0]["text"] if GOOD else "m0"
    return {"accepted_model": name, "used_outputs": len(rows), "results": [{"model": name, "probability": 0.987}]}
'''


@pytest.fixture
def tools(monkeypatch):
    monkeypatch.syspath_prepend(str(HOME))
    import fetch
    import server
    yield fetch, server
    for name in ("fetch", "server"):
        sys.modules.pop(name)


def upstream(good=True):
    models = [f"m{n}" for n in range(6)]
    samples = [{"source": m, "strict_valid": True, "text": m, "requested_count": 320} for m in models for _ in range(3)]
    return {"fingerprint.py": f"GOOD = {good}\n" + UPSTREAM, "data/unified_bank.json": json.dumps({"models": [{"id": m} for m in models]}),
            "data/gpt_reference.jsonl": "\n".join(map(json.dumps, samples)), "static/app.js": "no", "../evil.py": "no"}


def archive(files):
    data = BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        for name, text in files.items():
            item = tarfile.TarInfo("ModelTrace-sha/" + name)
            item.size = len(text.encode())
            tar.addfile(item, BytesIO(text.encode()))
        link = tarfile.TarInfo("ModelTrace-sha/link.py")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        tar.addfile(link)
    return data.getvalue()


def test_new_version_is_downloaded_tested_and_a_bad_one_is_not_used(tools, monkeypatch, tmp_path):
    fetch, server = tools
    latest = {}

    def get(url):
        if "api.github" in url:
            return json.dumps({"sha": latest["sha"], "commit": {"committer": {"date": "2026-12-22T03:47:45Z"}}}).encode()
        return archive(latest["files"])

    monkeypatch.setattr(fetch, "get", get)
    monkeypatch.setattr(server, "versions", lambda: fetch.versions(tmp_path))
    latest.update(sha="a" * 40, files=upstream())
    fetch.update(tmp_path)
    fetch.update(tmp_path)
    kept = {p.relative_to(tmp_path / ("a" * 40)).as_posix() for p in (tmp_path / ("a" * 40)).rglob("*") if p.is_file()}
    assert kept == {"fingerprint.py", "data/unified_bank.json", "data/gpt_reference.jsonl", "version.json"}
    server.refresh()
    assert server.active[0].name == "a" * 40 and server.active[1]["models"] == [f"m{n}" for n in range(6)]
    latest.update(sha="b" * 40, files=upstream(good=False))
    fetch.update(tmp_path)
    server.refresh()
    assert server.active[0].name == "a" * 40 and server.rejected == {"b" * 40}
    answers = [{"text": "m3", "expected_count": 320}] * 2
    assert server.run(server.active[0], {"do": "analyze", "answers": answers}) == {"accepted": "m3", "used": 2, "top": [["m3", 99]]}
    # The model declined in words three times: nothing to compare, not a broken analysis.
    declined = [{"text": "抱歉", "expected_count": 320}] * 3
    assert server.run(server.active[0], {"do": "analyze", "answers": declined}) == {"accepted": None, "used": 0, "top": []}
    for n in range(6):
        latest.update(sha=f"{n}" * 40)
        fetch.update(tmp_path)
    assert len(fetch.versions(tmp_path)) == fetch.KEEP


def test_worker_reports_a_crash_as_an_error(tools, tmp_path):
    (tmp_path / "fingerprint.py").write_text("raise SystemExit(3)")
    with pytest.raises(RuntimeError):
        tools[1].run(tmp_path, {"do": "challenges"})
