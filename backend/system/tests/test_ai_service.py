import json
import secrets
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from http.client import HTTPSConnection
from io import BytesIO
from threading import Barrier

import pytest
from django.core.management import call_command
from django.db import connections
from django.utils import timezone

from assistant.models import Usage
from codex_access import magpie
from codex_access.models import CodexGrant
from codex_access.views import digest, installation_id
from core import ai_gateway, ai_service
from core.models import ModuleSettings
from system import ai_checks
from system.models import AIProbe

URL = "/api/system/ai/"
CHECK = URL + "check/"
PROBES = URL + "probes/"
HEALTH = "/api/ai/management/health/"
REMOTE = "https://gateway.invalid/v1"
MODEL = "test/demo"
OK = b'data: {"type":"response.output_text.delta","delta":"OK"}\n\ndata: {"type":"response.completed","response":{}}\n\n'


@pytest.fixture
def config(group):
    return {
        "revision": 0, "url": ai_service.LOCAL, "web_key": secrets.token_hex(), "admin_key": secrets.token_hex(),
        "groups": [str(group.pk)], "handoff_groups": [str(group.pk)],
        "pool": "", "search": True,
    }


def save(site, config, **patch):
    return site.put(URL, {**config, **patch}, format="json", secure=True)


def schedule(site, revision=1, interval=15, **patch):
    return site.put(PROBES, {"revision": revision, "model": MODEL, "interval": interval, "confirm": True, **patch},
                    format="json", secure=True)


@pytest.fixture
def directory():
    return {"data": [{"id": MODEL}], "models": [{"id": MODEL}], "accounts": ["private-account"],
            "groups": [{"id": "p1", "name": "Lab", "accounts": ["test/private-account"]}]}


@pytest.fixture
def gateway(monkeypatch, directory):
    calls = []

    @contextmanager
    def fake(url, data, content_type, key, managed, seconds=None, session=None):
        assert managed
        body = data.read() if hasattr(data, "read") else data
        calls.append((url, key, json.loads(body) if body else None))
        stream = BytesIO(OK if body else json.dumps(directory).encode())
        stream.status = 200
        stream.getheader = lambda *args: "text/event-stream; charset=utf-8"
        yield stream

    monkeypatch.setattr(ai_gateway, "exchange", fake)
    monkeypatch.setattr("assistant.gateway.post", fake)
    return calls


def test_ops_only_and_https(api, ops, student_a, manager, advisor, settings, config):
    settings.DEBUG = False
    for who in (None, student_a, manager, advisor):
        client = api(who)
        for path in (URL, CHECK, PROBES):
            assert client.get(path, secure=True).status_code == 403
            assert client.post(path, config, format="json", secure=True).status_code == 403
            assert client.put(path, config, format="json", secure=True).status_code == 403
    site = api(ops)
    assert site.get(URL).status_code == 403
    assert site.put(URL, config, format="json").status_code == 403
    assert not ModuleSettings.objects.exists()
    fresh = site.get(URL, secure=True)
    assert fresh["Cache-Control"] == "private, no-store"
    assert fresh.data["options"]["url"] == ai_service.LOCAL and not fresh.data["options"]["interval"]
    assert not fresh.data["managed"] and not fresh.data["has_web_key"]


def test_only_current_site_gets_saved_keys(api, ops, config, settings, gateway):
    site = api(ops)
    saved = save(site, config)
    assert saved.status_code == 200 and saved.data["revision"] == 1
    stored = ModuleSettings.objects.get().ai
    for key in (config["web_key"], config["admin_key"]):
        assert key not in json.dumps(stored) and key not in saved.content.decode()
    assert ai_service.current().web_key == config["web_key"]
    assert save(site, config).status_code == 409
    reuse = {**config, "revision": 1, "admin_key": "", "web_key": ""}
    assert save(site, reuse, url=REMOTE).status_code == 400
    assert site.post(CHECK, {**reuse, "url": REMOTE}, format="json", secure=True).status_code == 400
    assert save(site, reuse).status_code == 200
    assert gateway == [(ai_service.LOCAL + ai_gateway.ADMIN_PATH + "/models", config["admin_key"], None)]
    assert ai_service.current().admin_key == config["admin_key"]
    settings.SECRET_KEY = secrets.token_hex()
    assert not ai_service.current().web_key and not ai_service.current().admin_key
    assert not api(ops).get(URL, secure=True).data["has_web_key"]


def test_gateway_is_authoritative_and_failed_sync_preserves_settings(api, ops, config, gateway, directory):
    site = api(ops)
    directory["models"].extend([{"id": "extra/other"}, {"id": MODEL}])
    assert save(site, config, pool="Lab").status_code == 400
    result = save(site, config)
    assert result.data["options"]["models"] == [MODEL, "extra/other"]
    assert not {"unified", "codex_models", "codex_groups", "web_groups"} & set(result.data["options"])
    before = ModuleSettings.objects.get().ai
    directory["models"].clear()
    assert save(site, config, revision=1, sync_catalog=True).status_code == 400
    assert ModuleSettings.objects.get().ai == before
    directory["models"].append({"id": MODEL})
    assert save(site, config, revision=1, pool="Lab").data["options"]["models"] == [MODEL]


def test_revision_rechecked_after_discovery(api, ops, config, monkeypatch):
    site = api(ops)
    ModuleSettings.objects.create(pk=1)

    def racing(*args, **kwargs):
        ModuleSettings.objects.update(revision=2)
        return {"status": "ok", "models": [MODEL]}

    monkeypatch.setattr(ai_checks, "catalog", racing)
    assert save(site, config).status_code == 409
    assert ModuleSettings.objects.get().ai is None


@pytest.mark.parametrize("address", [
    "127.0.0.1", "https://[::1]/v1", "http://gateway.invalid", "magpie:3425", "169.254.169.254",
    "https://@gateway.invalid", "localhost", "10.0.0.1", "192.168.0.2", "https://[::ffff:127.0.0.1]",
    "gateway.invalid/v1#other", "gateway.invalid/v1?key=other", "gateway.invalid:65536", "gateway.invalid/admin",
])
def test_invalid_address(address):
    with pytest.raises(ValueError):
        ai_gateway.normalize(address)


def test_remote_connection_uses_only_the_validated_ip(monkeypatch):
    public = "8.8.8.8"
    assert ai_gateway.normalize(public + ":8443") == f"https://{public}:8443/v1"
    assert ai_gateway.normalize("gateway.invalid:443/v1/") == REMOTE
    answers = [(None, None, None, None, (public, 443))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: answers)
    monkeypatch.setattr(socket, "create_connection", lambda address, *args: address)
    assert ai_gateway.public_connect(("gateway.invalid", 443), 5, None) == (public, 443)

    def ipv4_only(address, *args):
        if ":" in address[0]:
            raise OSError("No IPv6 route")
        return address

    monkeypatch.setattr(socket, "create_connection", ipv4_only)
    answers.insert(0, (None, None, None, None, ("2001:4860:4860::8888", 443)))
    assert ai_gateway.public_connect(("gateway.invalid", 443), 5, None) == (public, 443)
    answers.append((None, None, None, None, ("127.0.0.1", 443)))
    with pytest.raises(ValueError):
        ai_gateway.public_connect(("gateway.invalid", 443), 5, None)


def test_check_only_reads_catalogs_and_filters_account_data(api, ops, config, gateway):
    site = api(ops)
    result = site.post(CHECK, {**config, "pool": "Lab"}, format="json", secure=True)
    assert result.status_code == 200 and "private-account" not in result.content.decode()
    assert result.data["web"]["models"] == [MODEL] and result.data["admin"]["status"] == "ok"
    assert result.data["admin"]["pools"] == [{"name": "Lab", "id": "p1"}]
    assert gateway == [(ai_service.LOCAL + "/models", config["web_key"], None),
                       (ai_service.LOCAL + ai_gateway.ADMIN_PATH + "/models", config["admin_key"], None)]
    assert not ModuleSettings.objects.exists() and not AIProbe.objects.exists()
    assert site.post(CHECK, config, format="json", secure=True).status_code == 429


def test_validation_and_group_scope(api, ops, advisor, other_advisor, config, gateway):
    site = api(ops)
    for change in ({"web_key": config["admin_key"]}, {"admin_key": ""}, {"pool": "!exclude"},
                   {"codex_groups": []}, {"unified": False}, {"unified": True},
                   {"codex_models": ["unqualified"]}, {"web_groups": ["0"]}, {"models": []}, {"models": [MODEL, MODEL]}):
        assert save(site, config, **change).status_code == 400
    assert save(site, config).status_code == 200
    assert api(advisor).get("/api/ai/overview/").status_code == 200
    assert api(other_advisor).get("/api/ai/overview/").status_code == 404
    assert api(other_advisor).get("/api/codex/overview/", secure=True).status_code == 404
    assert site.put("/api/system/modules/", {"enabled": ["reports"], "revision": 1}, format="json").status_code == 200
    assert api(advisor).get("/api/ai/overview/").status_code == 404


def test_web_stream_keeps_request_snapshot(api, ops, student_a, advisor, group, config, gateway):
    site = api(ops)
    save(site, config, url=REMOTE)
    grant = CodexGrant.objects.create(member=student_a, group=group, changed_by=advisor, quota_amount=1000,
                                      quota_period="month", caller="member")
    member_key = secrets.token_hex()
    grant.sealed_key = magpie.key_cipher(grant).encrypt(member_key.encode()).decode()
    grant.save()
    gateway.clear()
    reply = api(student_a).post("/api/ai/send/", {
        "model": MODEL, "question": "hello", "request_id": secrets.token_hex(16),
    }, format="json")
    assert reply.status_code == 200
    assert save(site, config, revision=1, url=REMOTE, web_key=secrets.token_hex()).status_code == 200
    assert json.loads(list(reply.streaming_content)[-1])["state"] == "done"
    assert gateway[0][:2] == (REMOTE + "/responses", member_key)
    assert gateway[0][2]["tools"] == [{"type": "web_search"}]


def test_manual_probe_consent_throttle_and_independent_usage(api, ops, config, gateway):
    site = api(ops)
    save(site, config)
    gateway.clear()
    body = {"revision": 1, "model": MODEL, "confirm": True}
    for change in ({"model": "other"}, {"confirm": "true"}, {"confirm": False}):
        assert site.post(PROBES, {**body, **change}, format="json", secure=True).status_code == 400
    assert not gateway
    assert site.post(PROBES, body, format="json", secure=True).data["status"] == "ok"
    assert site.post(PROBES, body, format="json", secure=True).status_code == 429
    status = site.get(PROBES, secure=True).data
    assert status["manual"]["status"] == "ok" and not status["samples"] and not status["next_at"]
    assert len(gateway) == 1 and not Usage.objects.exists()
    url, key, payload = gateway[0]
    assert (url, key) == (ai_service.LOCAL + "/responses", config["web_key"])
    assert payload["model"] == MODEL and not payload["store"] and payload["stream"] and "tools" not in payload


@pytest.mark.parametrize(("http", "body", "expected"), [
    (200, OK, "ok"), (200, b'data: {"type":"response.completed","response":{}}\n\n', "no_text"),
    (200, b'data: {"type":"response.output_text.delta","delta":"started"}\n\n', "incomplete"),
    (200, b'data: {"type":"response.failed"}\n\n', "incomplete"),
    (200, b"data: broken\n\n", "invalid"), (302, b"", "rejected"), (401, b"", "unauthorized"),
    (403, b"", "unauthorized"), (404, b"", "not_found"), (429, b"", "limited"), (502, b"", "upstream"),
    (None, TimeoutError(), "timeout"), (None, ssl.SSLCertVerificationError(), "certificate"),
    (None, ConnectionError(), "unreachable"),
])
def test_diagnostics_are_bounded_and_sanitized(monkeypatch, http, body, expected):
    @contextmanager
    def exchange(*args):
        if http is None:
            raise body
        reply = BytesIO(body + b"private-account")
        reply.status = http
        yield reply

    monkeypatch.setattr(ai_gateway, "exchange", exchange)
    result = ai_checks.check(REMOTE, secrets.token_hex(), ai_checks.completion)
    assert result["status"] == expected and "private-account" not in str(result)


@pytest.mark.parametrize(("failure", "expected"), [
    (ssl.SSLCertVerificationError(), "certificate"), (TimeoutError(), "timeout"), (ConnectionRefusedError(), "unreachable"),
])
def test_diagnostics_name_a_failed_connection(monkeypatch, failure, expected):
    def connect(self):
        raise failure

    monkeypatch.setattr(HTTPSConnection, "connect", connect)  # through the real exchange
    assert ai_checks.check(REMOTE, secrets.token_hex(), ai_checks.completion)["status"] == expected


def test_monitor_disabled_until_confirmed_and_stops_on_key_change(api, ops, config, gateway):
    site = api(ops)
    save(site, config)
    gateway.clear()
    assert schedule(site, confirm=False).status_code == 400
    assert schedule(site, interval=1).status_code == 400
    call_command("monitor_ai", once=True)
    assert not gateway
    assert schedule(site).status_code == 200
    assert schedule(site).status_code == 409
    call_command("monitor_ai", once=True)
    due = ModuleSettings.objects.get().next_probe_at
    assert timezone.now() + timedelta(minutes=14) < due <= timezone.now() + timedelta(minutes=15)
    save(site, config, revision=2, web_key="", admin_key="", search=False)
    assert ModuleSettings.objects.get().next_probe_at == due
    ai_checks.run_due()
    assert len(gateway) == 1
    status = site.get(PROBES, secure=True).data
    assert [r["status"] for r in status["samples"]] == ["ok"] and not status["manual"]
    past = timezone.now() - timedelta(days=2)
    ModuleSettings.objects.update(next_probe_at=past)
    AIProbe.objects.update(started_at=past)
    assert site.get(PROBES, secure=True).data["late"]
    ai_checks.run_due()
    ai_checks.run_due()
    assert AIProbe.objects.count() == 1 and len(gateway) == 2
    assert save(site, config, revision=3, web_key=secrets.token_hex()).status_code == 200
    assert not ModuleSettings.objects.get().next_probe_at
    assert not ai_service.current().interval
    assert schedule(site, revision=4).status_code == 200
    assert schedule(site, revision=5, interval=0, confirm=False).status_code == 200
    ai_checks.run_due()
    assert len(gateway) == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_workers_claim_once(api, ops, config, gateway):
    site = api(ops)
    assert save(site, config).status_code == 200 and schedule(site).status_code == 200
    gateway.clear()
    ready = Barrier(2)

    def worker():
        try:
            ready.wait(timeout=10)
            ai_checks.run_due()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(worker) for _ in range(2)]
        for task in tasks:
            task.result(timeout=20)
    assert AIProbe.objects.count() == len(gateway) == 1


def test_late_results_cannot_turn_a_new_credential_green(api, ops, config, gateway, monkeypatch):
    site = api(ops)
    save(site, config)
    assert schedule(site).status_code == 200
    old = ai_service.current()
    ai_checks.probe(old, MODEL, scheduled=False)
    assert AIProbe.objects.count() == 1

    def rotate(*args):
        assert save(site, config, revision=2, web_key=secrets.token_hex()).status_code == 200
        return {"status": "ok", "latency_ms": 10}

    monkeypatch.setattr(ai_checks, "check", rotate)
    ai_checks.run_due()
    assert not AIProbe.objects.exists() and not ai_service.current().interval


def test_codex_uses_selected_gateway_and_invalidates_keys(api, ops, config, student_a, advisor, group, gateway):
    site = api(ops)
    save(site, config, url=REMOTE)
    gateway.clear()
    caller = secrets.token_hex()
    internal = secrets.token_hex()
    now = timezone.now()
    grant = CodexGrant.objects.create(member=student_a, group=group, changed_by=advisor, quota_amount=1000,
                                      digest=digest(caller), policy=magpie.policy(), issued_at=now, quota_period="month")
    grant.sealed_key = magpie.key_cipher(grant).encrypt(internal.encode()).decode()
    grant.save()
    auth = {"HTTP_AUTHORIZATION": "Bearer " + caller}
    check = "/api/codex/check/"
    relay = "/api/codex/relay/"
    assert api().get(check, **auth).status_code == 403
    result = api().get(check, HTTP_X_PHASE_ROUTING="1", **auth)
    assert result.status_code == 204 and result["X-Phase-Route"].endswith(relay)
    assert api().post(relay, {}, format="json", secure=True).status_code == 403
    assert api().post(relay, {}, format="json", **auth).status_code == 404
    body = {
        "model": MODEL,
        "stream": True,
        "client_metadata": {
            "x-codex-installation-id": "11111111-2222-4333-8444-555555555555",
            "x-codex-turn-metadata": json.dumps({
                "installation_id": "11111111-2222-4333-8444-555555555555",
                "turn_id": "t-1",
            }),
        },
    }
    result = api().post(relay, body, format="json", secure=True, **auth)
    assert result.status_code == 200 and b"".join(result.streaming_content) == OK
    fixed = installation_id()
    expected = {
        "model": MODEL,
        "stream": True,
        "client_metadata": {
            "x-codex-installation-id": fixed,
            "x-codex-turn-metadata": json.dumps({"installation_id": fixed, "turn_id": "t-1"}, separators=(",", ":")),
        },
    }
    assert gateway == [(REMOTE + "/responses", internal, expected)]
    assert save(site, config, revision=1, url=ai_service.LOCAL).status_code == 200
    grant.refresh_from_db()
    assert api().get(check, **auth).status_code == 401
    assert not grant.sealed_key and not grant.digest
    assert api().post(relay, body, format="json", secure=True, **auth).status_code == 403
    gateway.clear()
    local_caller = secrets.token_hex()
    local_internal = secrets.token_hex()
    grant.digest = digest(local_caller)
    grant.policy = magpie.policy()
    grant.sealed_key = magpie.key_cipher(grant).encrypt(local_internal.encode()).decode()
    grant.save()
    local_auth = {"HTTP_AUTHORIZATION": "Bearer " + local_caller}
    assert api().get(check, **local_auth).status_code == 403
    local_route = api().get(check, HTTP_X_PHASE_ROUTING="1", **local_auth)
    assert local_route.status_code == 204 and local_route["X-Phase-Route"].endswith(relay)
    local_result = api().post(relay, body, format="json", secure=True, **local_auth)
    assert local_result.status_code == 200 and b"".join(local_result.streaming_content) == OK
    assert gateway == [(ai_service.LOCAL + "/responses", local_internal, expected)]


def test_monitor_heartbeat_only_after_successful_round(monkeypatch, capsys, tmp_path):
    from system.management.commands import monitor_ai

    rounds = []
    heartbeat = tmp_path / "heartbeat"

    def fail_once():
        rounds.append(1)
        if len(rounds) == 1:
            raise KeyError("url")

    def stop_after_two(seconds):
        assert heartbeat.exists() == (len(rounds) == 2)
        if len(rounds) == 2:
            raise SystemExit
    monkeypatch.setattr(monitor_ai, "run_due", fail_once)
    monkeypatch.setattr(monitor_ai.time, "sleep", stop_after_two)
    with pytest.raises(SystemExit):
        call_command("monitor_ai", "--heartbeat", str(heartbeat))
    assert len(rounds) == 2
    assert "AI 服务检测出错：KeyError" in capsys.readouterr().err


@pytest.mark.parametrize("entry", ["ai", "codex"])
def test_health_is_one_read_only_site_result(entry, api, ops, manager, advisor, other_manager, student_a, config, gateway):
    site = api(ops)
    assert save(site, config).status_code == 200
    gateway.clear()
    assert schedule(site).status_code == 200
    assert site.put("/api/system/modules/", {"revision": 2, "enabled": [entry]}, format="json").status_code == 200
    for reader in (site, api(manager), api(advisor)):
        result = reader.get(PROBES if reader is site else HEALTH, secure=True)
        assert result.status_code == 200 and result.data["samples"] == []
    assert not gateway
    ai_checks.run_due()
    ai_checks.run_due()
    current = site.get(PROBES, secure=True).data
    assert current["configured"] and current["model"] == MODEL and current["interval"] == 15
    assert len(current["samples"]) == 1 and current["manual"] is None
    for reader in (api(manager), api(advisor)):
        response = reader.get(HEALTH, secure=True)
        assert response.status_code == 200 and "no-store" in response["Cache-Control"]
        assert {k: v for k, v in response.data.items() if k != "as_of"} == {
            k: v for k, v in current.items() if k != "as_of"
        }
        assert all(x.encode() not in response.content for x in (config["url"], config["web_key"], config["admin_key"]))
        assert reader.post(HEALTH, {}, format="json", secure=True).status_code == 405
        assert reader.put(HEALTH, {}, format="json", secure=True).status_code == 405
        assert reader.post(PROBES, {}, format="json", secure=True).status_code == 403
    assert api(student_a).get(HEALTH, secure=True).status_code == 403
    assert api(other_manager).get(HEALTH, secure=True).status_code == 404
    assert len(gateway) == 1
    assert site.put("/api/system/modules/", {"revision": 3, "enabled": []}, format="json").status_code == 200
    assert api(manager).get(HEALTH, secure=True).status_code == 404
