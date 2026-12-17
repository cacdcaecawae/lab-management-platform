import json
import secrets
import zipfile
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from io import BytesIO
from threading import Event

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, connections
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from codex_access import magpie
from codex_access.models import CodexGrant

BASE = "/api/codex/"
GROUPS = [{"id": "k3v9qa", "name": "Demo", "accounts": ["test/one"]},
          {"id": "p7x2md", "name": "New", "accounts": ["test/two"]}]


@pytest.fixture
def gateway(group, settings, monkeypatch):
    settings.PHASE_CODEX_MODELS = ["test/model"]
    settings.PHASE_CODEX_ADMIN_KEY = secrets.token_hex()
    settings.PHASE_CODEX_GROUPS = [str(group.pk)]
    settings.PHASE_CODEX_GATEWAY = "https://gateway.invalid/v1"
    settings.PHASE_CODEX_POOL = "Demo"
    keys = []

    def kept(ref):  # like Magpie: a group is named by id or name in any case, and kept by its id
        return "@" + next(g["id"] for g in GROUPS if ref[1:].lower() in (g["id"], g["name"].lower()))

    def fake(action="", **fields):
        secret = ""
        if action == "add-key":
            assert fields["readOnly"] is True
            usage = {k: {"calls": 3, "tokens": 80, "cost": .5} for k in ("today", "month", "total")}
            keys.append({"id": secrets.token_hex(12), "spend": usage, **fields})
        elif action:
            key_id = fields.pop("key")
            row = next(k for k in keys if k["id"] == key_id)
            if action == "rotate-key":
                pool = settings.PHASE_CODEX_POOL
                assert (row.get("accounts") or []) == ([kept("@" + pool)] if pool else [])
                assert row["mcp"] == ["-"]
                assert row["models"] == settings.PHASE_CODEX_MODELS and row["readOnly"] is False
                secret = secrets.token_hex()
            elif action in ("on-key", "off-key"):
                row["off"] = action == "off-key"
            else:
                if action == "accounts-key":
                    fields["accounts"] = [kept(a) for a in fields["accounts"]]
                row.update(fields)
        return {"keys": keys, "secret": secret, "accountNames": {"private": "hidden"}, "accountGroups": GROUPS}

    monkeypatch.setattr(magpie, "request", fake)
    return keys


def set_limit(client, user, amount):
    return client.patch(f"{BASE}members/{user.pk}/", {"monthly_tokens": amount}, format="json", secure=True)


def issue(client, replace=False):
    return client.post(BASE + "key/", {"replace": replace}, format="json", secure=True)


def check(client, key):
    return client.get(BASE + "check/", HTTP_AUTHORIZATION="Bearer " + key).status_code


def test_roles_and_opt_in(api, settings, advisor, other_advisor, manager, student_a, ops, gateway):
    path = BASE + "overview/"
    assert api(ops).get(path, secure=True).status_code == 403
    assert api(other_advisor).get(path, secure=True).status_code == 404
    assert api(student_a).get("/api/auth/me/").data["codex_enabled"]
    assert api(student_a).get(path).status_code == 403
    settings.PHASE_CODEX_GROUPS.append(str(other_advisor.group_id))
    assert set_limit(api(other_advisor), student_a, 10).status_code == 404
    for user in (manager, student_a):
        assert set_limit(api(user), student_a, 10).status_code == 403
        assert issue(api(user)).status_code == 403
    assert set_limit(api(advisor), student_a, -1).status_code == 400
    assert not gateway and not CodexGrant.objects.exists()


def test_module_pause_checks_existing_keys_and_expires_activation(api, ops, advisor, student_a, gateway):
    site, client = api(ops), api(student_a)
    url = "/api/system/modules/"
    set_limit(api(advisor), student_a, 500)
    key = issue(client).data["key"]
    CodexGrant.objects.update(ticket_digest=secrets.token_hex(), ticket_until=timezone.now() + timedelta(minutes=5))
    assert check(api(), key) == 204
    assert site.put(url, {"revision": 0, "enabled": ["ai", "reports"]}, format="json").status_code == 200
    assert check(api(), key) == 401 and not client.get("/api/auth/me/").data["codex_enabled"]
    assert not CodexGrant.objects.get().ticket_digest
    assert client.get(BASE + "overview/", secure=True).status_code == 404
    assert site.put(url, {"revision": 1, "enabled": ["codex"]}, format="json").status_code == 200
    assert check(api(), key) == 204 and len(gateway) == 1
    assert client.get("/api/ai/overview/").status_code == 404


def test_only_owner_receives_key_and_limit_survives_rotation(api, advisor, student_a, student_b, settings, gateway):
    teacher, client = api(advisor), api(student_a)
    assert set_limit(teacher, student_a, 10000).status_code == 200
    key = issue(client)
    assert key.status_code == 201 and key["Cache-Control"] == "private, no-store"
    old = key.data["key"]
    assert check(api(), old) == 204 and check(api(), secrets.token_hex()) == 401
    assert issue(client).status_code == 409
    assert issue(client, True).status_code == 429
    assert issue(api(student_b), True).status_code == 403
    assert api(student_b).delete(BASE + "key/", secure=True).status_code == 404
    assert check(api(), old) == 204
    assert issue(teacher, True).status_code == 403
    assert len(gateway) == 1
    row = CodexGrant.objects.get()
    assert old not in str(row.__dict__)
    assert gateway[0]["limit"]["tokens"] == 10000
    assert set_limit(teacher, student_a, 12000).data["synced"]
    assert gateway[0]["limit"]["tokens"] == 12000
    CodexGrant.objects.update(issued_at=timezone.now() - timedelta(minutes=1))
    new = issue(client, True).data["key"]
    assert new != old and check(api(), new) == 204 and check(api(), old) == 401
    assert len(gateway) == 1 and gateway[0]["id"] == row.caller
    overview = teacher.get(BASE + "overview/", secure=True)
    for private in [old, new, row.digest, row.caller, row.label, settings.PHASE_CODEX_ADMIN_KEY, "accountNames"]:
        assert private not in overview.content.decode()
    item = next(m for m in overview.data["members"] if m["id"] == student_a.pk)
    assert item["usage"]["today"] == {"calls": 3, "tokens": 80}
    assert item["usage"]["month"] == {"calls": 3, "tokens": 80}
    assert "suffix" not in item
    own = client.get(BASE + "overview/", secure=True).data["members"]
    assert len(own) == 1 and own[0]["suffix"] == new[-4:]
    assert client.delete(BASE + "key/", secure=True).data["synced"]
    assert check(api(), new) == 401 and gateway[0]["off"]
    assert check(api(), issue(client).data["key"]) == 204


def test_eligibility_checked_on_each_request(api, advisor, student_a, other_group, settings, gateway):
    set_limit(api(advisor), student_a, 200)
    key = issue(api(student_a)).data["key"]
    settings.PHASE_CODEX_MODELS = ["test/other"]
    assert check(api(), key) == 401
    settings.PHASE_CODEX_MODELS = ["test/model"]
    student_a.must_change_password = True
    student_a.save()
    assert check(api(), key) == 401
    student_a.must_change_password = False
    student_a.is_active = False
    student_a.save()
    assert check(api(), key) == 401
    student_a.is_active = True
    student_a.group = other_group
    student_a.save()
    settings.PHASE_CODEX_GROUPS.append(str(other_group.pk))
    assert check(api(), key) == 401
    assert issue(api(student_a)).status_code == 403


def test_pause_survives_gateway_failure(api, advisor, student_a, gateway, monkeypatch):
    teacher = api(advisor)
    set_limit(teacher, student_a, 700)
    key = issue(api(student_a)).data["key"]

    def offline(*args, **kwargs):
        raise magpie.Unavailable()

    monkeypatch.setattr(magpie, "request", offline)
    assert set_limit(teacher, student_a, 800).status_code == 503
    assert CodexGrant.objects.get().monthly_tokens == 700
    assert not teacher.get(BASE + "overview/", secure=True).data["available"]
    assert not set_limit(teacher, student_a, 0).data["synced"]
    assert check(api(), key) == 401
    assert issue(api(student_a)).status_code == 403


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("pause", [True, False])
def test_phase_blocks_old_key_before_gateway_reply(api, advisor, student_a, gateway, monkeypatch, pause):
    teacher, student = api(advisor), api(student_a)
    set_limit(teacher, student_a, 500)
    key = issue(student).data["key"]
    waiting, resume = Event(), Event()
    request = magpie.request

    def slow(*args, **kwargs):
        if not waiting.is_set():
            waiting.set()
            assert resume.wait(10)
        return request(*args, **kwargs)

    def revoke():
        try:
            if pause:
                return set_limit(api(advisor), student_a, 0)
            return api(student_a).delete(BASE + "key/", secure=True)
        finally:
            connections.close_all()

    monkeypatch.setattr(magpie, "request", slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(revoke)
        try:
            assert waiting.wait(10)
            assert check(api(), key) == 401
            if not pause:
                new = issue(student).data["key"]
        finally:
            resume.set()
        assert result.result(timeout=10).data["synced"]
    if pause:
        assert gateway[0]["off"] and issue(student).status_code == 403
    else:
        assert not gateway[0].get("off") and check(api(), new) == 204


def test_overlapping_revocations_do_not_send_a_second_disable(api, advisor, student_a, gateway, monkeypatch):
    student = api(student_a)
    set_limit(api(advisor), student_a, 500)
    issue(student)
    request = magpie.request
    actions = []

    def overlap(action="", **kwargs):
        snapshot = deepcopy(request(action, **kwargs))
        actions.append(action)
        if len(actions) == 1:
            assert api(student_a).delete(BASE + "key/", secure=True).data["synced"]
        return snapshot

    monkeypatch.setattr(magpie, "request", overlap)
    assert student.delete(BASE + "key/", secure=True).data["synced"]
    assert gateway[0]["off"] and actions.count("off-key") == 1


@pytest.mark.parametrize("failed", ["models-key", "accounts-key"])
def test_policy_timeout_never_allows_a_later_policy_to_be_overwritten(
        api, advisor, student_a, gateway, monkeypatch, settings, failed):
    set_limit(api(advisor), student_a, 500)
    original = magpie.request
    delayed = {}

    def reject(action="", **kwargs):
        if action == failed:
            delayed.update(kwargs)
            raise magpie.Unavailable()
        return original(action, **kwargs)

    monkeypatch.setattr(magpie, "request", reject)
    assert issue(api(student_a)).status_code == 503
    assert not CodexGrant.objects.get().digest and gateway[0]["readOnly"]
    monkeypatch.setattr(magpie, "request", original)
    settings.PHASE_CODEX_MODELS = ["test/new"]
    settings.PHASE_CODEX_POOL = "New"
    assert issue(api(student_a)).status_code == 409
    assert set_limit(api(advisor), student_a, 500).status_code == 409
    original(failed, **delayed)
    call_command("hold_codex", "--pending-only", "--confirm")
    assert set_limit(api(advisor), student_a, 500).data["synced"]
    assert issue(api(student_a)).status_code == 201
    assert len(gateway) == 1 and gateway[0]["models"] == ["test/new"] and gateway[0]["accounts"] == ["@p7x2md"]


def test_account_group_is_named_in_settings_and_kept_by_its_gateway_id(api, advisor, student_a, gateway, settings):
    student = api(student_a)
    set_limit(api(advisor), student_a, 500)
    settings.PHASE_CODEX_POOL = "demo"
    assert issue(student).status_code == 201 and gateway[0]["accounts"] == ["@k3v9qa"]
    CodexGrant.objects.update(issued_at=timezone.now() - timedelta(minutes=1))
    settings.PHASE_CODEX_POOL = "Typo"
    assert issue(student, True).status_code == 503
    grant = CodexGrant.objects.get()
    assert grant.digest and grant.unconfirmed_tokens is None and not grant.sync_pending  # no operator hold
    settings.PHASE_CODEX_POOL = "p7x2md"
    assert issue(student, True).status_code == 201 and gateway[0]["accounts"] == ["@p7x2md"]
    # A quota the gateway does not confirm still pauses the key, whatever the group setting says.
    CodexGrant.objects.update(issued_at=timezone.now() - timedelta(minutes=1))
    settings.PHASE_CODEX_POOL = "Typo"
    gateway[0]["limit"] = {"period": "month", "tokens": 501}
    assert issue(student, True).data["code"] == "limit_unconfirmed" and CodexGrant.objects.get().sync_pending


def test_pool_must_cover_all_providers_before_issuing_and_on_each_request(
        api, advisor, student_a, gateway, settings, monkeypatch):
    settings.PHASE_CODEX_MODELS = ["test/model", "second/other"]
    student = api(student_a)
    set_limit(api(advisor), student_a, 500)
    before = deepcopy(gateway)
    assert issue(student).status_code == 503
    assert gateway == before and not CodexGrant.objects.get().sync_pending

    accounts = ["Test/one", "second/two"]
    monkeypatch.setitem(GROUPS[0], "accounts", accounts)
    key = issue(student).data["key"]
    assert check(api(), key) == 204
    CodexGrant.objects.update(issued_at=timezone.now() - timedelta(minutes=1))
    before = deepcopy(gateway)
    for invalid in ([], ["test/one"], ["test/one", "second/"], ["second/!two", "test/one"], None):
        monkeypatch.setitem(GROUPS[0], "accounts", invalid)
        assert check(api(), key) == 403
        assert issue(student, True).status_code == 503
        assert not student.get(BASE + "overview/", secure=True).data["available"]
    assert gateway == before
    monkeypatch.setitem(GROUPS[0], "accounts", accounts)
    assert check(api(), key) == 204
    gateway[0]["accounts"] = ["@p7x2md"]
    assert check(api(), key) == 403
    gateway[0]["accounts"] = ["@k3v9qa"]
    gateway[0]["models"] = [*gateway[0]["models"], "extra/model"]
    assert check(api(), key) == 403


def test_pool_removed_during_rotation_keeps_the_new_key_on_hold(api, advisor, student_a, gateway, monkeypatch):
    set_limit(api(advisor), student_a, 500)
    original = magpie.request

    def remove(action="", **fields):
        result = original(action, **fields)
        if action == "rotate-key":
            result["accountGroups"] = []
        return result

    monkeypatch.setattr(magpie, "request", remove)
    response = issue(api(student_a))
    assert response.status_code == 503 and response.data["code"] == "rotation_unconfirmed"
    grant = CodexGrant.objects.get()
    assert not grant.digest and grant.sync_pending and grant.unconfirmed_tokens == 0


@pytest.mark.parametrize("scoped", [True, False])
def test_gateway_read_is_only_required_for_valid_scoped_requests(
        api, advisor, student_a, gateway, settings, monkeypatch, scoped):
    if not scoped:
        settings.PHASE_CODEX_POOL = ""
    set_limit(api(advisor), student_a, 500)
    key = issue(api(student_a)).data["key"]
    reads = []

    def unavailable():
        reads.append(True)
        raise magpie.Unavailable()

    monkeypatch.setattr(magpie, "request", unavailable)
    assert check(api(), secrets.token_hex()) == 401 and not reads
    assert check(api(), key) == (403 if scoped else 204)
    assert len(reads) == int(scoped)


@pytest.mark.parametrize("late", [True, False])
def test_unconfirmed_rotation_retires_old_key_but_keeps_usage(api, advisor, student_a, gateway, monkeypatch, late):
    student = api(student_a)
    set_limit(api(advisor), student_a, 1000)
    old = issue(student).data["key"]
    CodexGrant.objects.update(issued_at=timezone.now() - timedelta(minutes=1))
    original = magpie.request

    def drop_reply(action="", **kwargs):
        if late and action == failure:
            raise magpie.Unavailable()
        result = original(action, **kwargs)
        if action == failure:
            raise magpie.Unavailable()
        return result

    monkeypatch.setattr(magpie, "request", drop_reply)
    failure = ""  # Preflight read before any writes
    assert issue(student, True).status_code == 503
    assert check(api(), old) == 403  # Group membership cannot be confirmed during the outage.
    failure = "rotate-key"
    assert check(api(), old) == 204
    lost = issue(student, True)
    assert lost.status_code == 503 and lost.data["code"] == "rotation_unconfirmed"
    assert check(api(), old) == 401
    row = student.get(BASE + "overview/", secure=True).data["members"][0]
    assert not row["issued"] and not row["suffix"] and row["operator_required"]
    monkeypatch.setattr(magpie, "request", original)
    assert issue(student).status_code == 409 and set_limit(api(advisor), student_a, 900).status_code == 409
    if late:
        original("rotate-key", key=gateway[0]["id"])
    assert issue(student).status_code == 409
    call_command("hold_codex", "--confirm")
    assert set_limit(api(advisor), student_a, 1000).data["synced"]
    assert check(api(), issue(student).data["key"]) == 204 and len(gateway) == 1


@pytest.mark.django_db(transaction=True)
def test_worker_exit_during_rotation_leaves_a_committed_hold(api, advisor, student_a, gateway, monkeypatch):
    set_limit(api(advisor), student_a, 300)

    def crash(*args):
        raise RuntimeError("worker stopped")

    monkeypatch.setattr(magpie, "rotate", crash)
    with pytest.raises(RuntimeError, match="worker stopped"):
        issue(api(student_a))
    assert CodexGrant.objects.get().unconfirmed_tokens == 0 and issue(api(student_a)).status_code == 409


@pytest.mark.parametrize("change", ["pause", "disable", "revoke"])
def test_revoke_during_rotation_never_delivers_a_new_key(api, advisor, student_a, gateway, monkeypatch, change):
    set_limit(api(advisor), student_a, 300)
    rotate = magpie.rotate

    def concurrent(*args):
        if change == "pause":
            set_limit(api(advisor), student_a, 0)
        elif change == "disable":
            student_a.is_active = False
            student_a.save(update_fields=["is_active"])
        else:
            api(student_a).delete(BASE + "key/", secure=True)
        return rotate(*args)

    monkeypatch.setattr(magpie, "rotate", concurrent)
    response = issue(api(student_a))
    assert response.status_code == 409 and "key" not in response.data
    row = CodexGrant.objects.get()
    assert row.digest is None and row.unconfirmed_tokens is None


def test_offline_reconciliation_of_uncertain_keys_preserves_other_members(api, advisor, student_a, student_b, gateway):
    for student in [student_a, student_b]:
        set_limit(api(advisor), student, 100)
    other = issue(api(student_b)).data["key"]
    CodexGrant.objects.filter(member=student_a).update(unconfirmed_tokens=0, sync_pending=True)
    with pytest.raises(CommandError):
        call_command("hold_codex", "--pending-only")
    call_command("hold_codex", "--pending-only", "--confirm")
    assert issue(api(student_a)).status_code == 409
    assert set_limit(api(advisor), student_a, 90).data["synced"]
    assert check(api(), issue(api(student_a)).data["key"]) == 204
    assert check(api(), other) == 204


def test_gateway_only_restore_requires_reconciliation(api, advisor, student_a, gateway):
    teacher, student = api(advisor), api(student_a)
    set_limit(teacher, student_a, 900)
    key = issue(student).data["key"]
    with pytest.raises(CommandError):
        call_command("hold_codex")
    assert check(api(), key) == 204
    call_command("hold_codex", "--confirm")
    gateway[0]["limit"]["tokens"] = 9000
    assert check(api(), key) == 401 and issue(student).status_code == 409
    assert set_limit(teacher, student_a, 900).data["synced"]
    assert gateway[0]["limit"]["tokens"] == 900
    assert check(api(), key) == 401 and check(api(), issue(student).data["key"]) == 204


def test_invalid_usage_is_unknown():
    assert magpie.usage({"spend": {"today": {"calls": 1}}}) is None
    assert magpie.usage({"spend": {"month": {"calls": True, "tokens": -1}}}) is None


def test_personal_setup_is_one_time_scoped_and_has_no_key(api, advisor, student_a, student_b, gateway, settings, tmp_path):
    settings.PHASE_CODEX_HELPER = tmp_path / "PhaseCodex.exe"
    teacher, client = api(advisor), api(student_a)
    set_limit(teacher, student_a, 5000)
    assert client.post(BASE + "setup/", secure=True).status_code == 404
    with settings.PHASE_CODEX_HELPER.open("wb") as binary:
        binary.truncate(4 * 1024 * 1024 + 1)
    assert not client.get(BASE + "overview/", secure=True).data["windows"]
    assert client.post(BASE + "setup/", secure=True).status_code == 404
    assert not CodexGrant.objects.get().ticket_digest
    settings.PHASE_CODEX_HELPER.write_bytes(b"test only")
    assert api(student_b).post(BASE + "setup/", secure=True).status_code == 403

    def ticket():
        result = client.post(BASE + "setup/", {"replace": True, "replace_setup": True}, format="json", secure=True)
        assert result["Cache-Control"] == "private, no-store"
        with zipfile.ZipFile(BytesIO(b"".join(result.streaming_content))) as bundle:
            assert bundle.namelist() == ["PhaseCodex.exe", "setup.json"]
            data = json.loads(bundle.read("setup.json"))
        assert set(data) == {"site", "ticket", "expires"} and data["site"] == "https://testserver/"
        grant = CodexGrant.objects.get()
        assert data["ticket"] not in str(grant.__dict__)
        return data["ticket"]

    def activate(code):
        return api().post(BASE + "activate/", secure=True, HTTP_AUTHORIZATION="Bearer " + code)

    canceled = ticket()
    assert issue(client).status_code == 409
    assert client.post(BASE + "setup/", secure=True).status_code == 409
    assert client.get(BASE + "overview/", secure=True).data["members"][0]["setup_pending"]
    assert all("setup_pending" not in m for m in teacher.get(BASE + "overview/", secure=True).data["members"]
               if m["id"] == student_a.id)
    assert api(student_b).delete(BASE + "setup/", secure=True).status_code == 409
    assert client.delete(BASE + "setup/", secure=True).status_code == 204
    assert not client.get(BASE + "overview/", secure=True).data["members"][0]["setup_pending"]
    assert activate(canceled).status_code == 403
    first, second = ticket(), ticket()
    assert len(gateway) == 1 and gateway[0]["readOnly"] and not CodexGrant.objects.get().digest
    assert activate(first).status_code == 403
    student_a.is_active = False
    student_a.save(update_fields=["is_active"])
    student_a.is_active = True
    student_a.save(update_fields=["is_active"])
    assert activate(second).status_code == 403
    second = ticket()
    CodexGrant.objects.update(ticket_until=timezone.now() - timedelta(seconds=1))
    assert activate(second).status_code == 403
    assert client.delete(BASE + "setup/", secure=True).status_code == 409
    active = ticket()
    settings.PHASE_CODEX_MODELS = ["other/model"]
    assert activate(active).status_code == 503
    settings.PHASE_CODEX_MODELS = ["test/model"]
    response = activate(active)
    assert response.status_code == 201 and response["Cache-Control"] == "private, no-store"
    assert activate(active).status_code == 403
    assert client.delete(BASE + "setup/", secure=True).status_code == 409
    assert client.post(BASE + "setup/", secure=True).status_code == 409
    canceled = ticket()
    assert client.delete(BASE + "setup/", secure=True).status_code == 204
    assert activate(canceled).status_code == 403
    new = ticket()
    assert check(api(), response.data["key"]) == 204
    set_limit(teacher, student_a, 0)
    assert activate(new).status_code == 403 and not CodexGrant.objects.get().ticket_digest


@pytest.mark.parametrize("readable", [True, False])
def test_ambiguous_limit_change_is_confirmed_or_blocked(api, advisor, student_a, gateway, monkeypatch, readable):
    teacher, student = api(advisor), api(student_a)
    set_limit(teacher, student_a, 250)
    key = issue(student).data["key"]
    request = magpie.request
    lost = False

    def lost_response(action="", **kwargs):
        nonlocal lost
        if lost and not readable:
            raise magpie.Unavailable()
        result = request(action, **kwargs)
        if action == "limit-key":
            lost = True
            raise magpie.Unavailable()
        return result

    monkeypatch.setattr(magpie, "request", lost_response)
    assert set_limit(teacher, student_a, 400).data["synced"] is readable
    assert gateway[0]["limit"]["tokens"] == 400
    grant = CodexGrant.objects.get()
    assert grant.monthly_tokens == 400 and grant.sync_pending is not readable
    assert check(api(), key) == (204 if readable else 401)
    if not readable:
        assert issue(student, True).status_code == 409
        assert student.post(BASE + "setup/", {"replace": True}, format="json", secure=True).status_code == 409
    monkeypatch.setattr(magpie, "request", request)
    assert set_limit(teacher, student_a, 400).data["synced"]
    assert check(api(), key) == 204


def test_late_increase_cannot_overwrite_a_reduced_quota_even_after_pause(
    api, advisor, student_a, gateway, monkeypatch,
):
    teacher, student = api(advisor), api(student_a)
    set_limit(teacher, student_a, 250)
    key = issue(student).data["key"]
    request = magpie.request
    writes = []

    def delayed(action="", **kwargs):
        if action == "limit-key":
            writes.append(kwargs)
            if len(writes) == 1:
                raise magpie.Unavailable()
        return request(action, **kwargs)

    monkeypatch.setattr(magpie, "request", delayed)
    assert not set_limit(teacher, student_a, 800).data["synced"]
    assert check(api(), key) == 401
    assert set_limit(teacher, student_a, 90).status_code == 409
    assert set_limit(teacher, student_a, 0).status_code == 200
    assert set_limit(teacher, student_a, 90).status_code == 409
    assert len(writes) == 1
    request("limit-key", **writes[0])
    assert set_limit(teacher, student_a, 90).data["synced"]
    assert check(api(), key) == 401
    assert issue(student).status_code == 201
    assert len(writes) == 2 and gateway[0]["limit"]["tokens"] == 90


@pytest.mark.django_db(transaction=True)
def test_crash_after_increase_leaves_committed_hold(api, advisor, student_a, gateway, monkeypatch):
    teacher, student = api(advisor), api(student_a)
    set_limit(teacher, student_a, 100)
    key = issue(student).data["key"]
    write = magpie.write_limit

    def crash(grant):
        assert write(grant)
        raise RuntimeError("worker stopped")

    with monkeypatch.context() as failure:
        failure.setattr(magpie, "write_limit", crash)
        with pytest.raises(RuntimeError, match="worker stopped"):
            set_limit(teacher, student_a, 800)
    assert gateway[0]["limit"]["tokens"] == 800
    saved = CodexGrant.objects.get()
    assert saved.sync_pending and saved.unconfirmed_tokens == 800
    assert check(api(), key) == 401 and issue(student, True).status_code == 409
    assert set_limit(teacher, student_a, 90).data["synced"]
    assert gateway[0]["limit"]["tokens"] == 90 and check(api(), key) == 204


def test_delayed_disable_cannot_hit_a_replacement_key(api, advisor, student_a, gateway, monkeypatch):
    teacher, student = api(advisor), api(student_a)
    set_limit(teacher, student_a, 100)
    key = issue(student).data["key"]
    request = magpie.request

    def delayed(action="", **kwargs):
        if action == "off-key":
            raise magpie.Unavailable()
        return request(action, **kwargs)

    monkeypatch.setattr(magpie, "request", delayed)
    assert not student.delete(BASE + "key/", secure=True).data["synced"]
    assert check(api(), key) == 401 and issue(student).status_code == 409
    assert set_limit(teacher, student_a, 0).status_code == 200
    assert set_limit(teacher, student_a, 100).status_code == 409
    request("off-key", key=gateway[0]["id"])
    call_command("hold_codex", "--confirm")
    assert set_limit(teacher, student_a, 100).data["synced"]
    assert check(api(), issue(student).data["key"]) == 204 and not gateway[0]["off"]


@pytest.mark.django_db(transaction=True)
def test_legacy_grants_start_on_hold_after_migration(advisor, student_a):
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    previous = [("codex_access", "0002_quota_recovery")]
    try:
        state = executor.migrate(previous)
        old = state.apps.get_model("codex_access", "CodexGrant")
        for member, tokens in ((advisor, 0), (student_a, 400)):
            old.objects.create(member_id=member.pk, group_id=member.group_id, changed_by_id=advisor.pk, monthly_tokens=tokens)
    finally:
        MigrationExecutor(connection).migrate(leaves)
    assert list(CodexGrant.objects.values_list("unconfirmed_tokens", flat=True)) == [0, 0]
    assert CodexGrant().unconfirmed_tokens is None


def test_unmatched_restore_blocks_even_first_grant(api, advisor, student_a, gateway, tmp_path, settings):
    teacher = api(advisor)
    settings.PHASE_CODEX_HELPER = tmp_path / "PhaseCodex.exe"
    marker = tmp_path / "reconcile"
    marker.mkdir()
    assert api(student_a).get(BASE + "overview/", secure=True).data["members"][0]["operator_required"]
    assert set_limit(teacher, student_a, 100).status_code == 409
    assert not gateway and not CodexGrant.objects.exists()
    call_command("hold_codex", "--confirm")
    assert set_limit(teacher, student_a, 100).status_code == 409
    marker.rmdir()
    assert set_limit(teacher, student_a, 60).status_code == 200
    assert len(gateway) == 1


def test_restored_grant_needs_operator_before_reopening(api, advisor, student_a, gateway):
    teacher, student = api(advisor), api(student_a)
    set_limit(teacher, student_a, 100)
    CodexGrant.objects.update(unconfirmed_tokens=0, sync_pending=True)
    assert student.get(BASE + "overview/", secure=True).data["members"][0]["operator_required"]
    assert set_limit(teacher, student_a, 90).status_code == 409
    assert set_limit(teacher, student_a, 0).status_code == 200
    assert set_limit(teacher, student_a, 90).status_code == 409
    gateway[0]["limit"]["tokens"] = 800
    call_command("hold_codex", "--confirm")
    assert not student.get(BASE + "overview/", secure=True).data["members"][0]["operator_required"]
    assert set_limit(teacher, student_a, 90).data["synced"]
    assert gateway[0]["limit"]["tokens"] == 90 and issue(student).status_code == 201


@pytest.mark.parametrize("late", [True, False])
def test_uncertain_first_caller_is_never_created_twice(api, advisor, student_a, gateway, monkeypatch, late):
    teacher = api(advisor)
    set_limit(teacher, student_a, 0)
    original = magpie.request
    attempts = []

    def delay(action="", **kwargs):
        if action == "add-key":
            attempts.append(kwargs)
            if not late:
                original(action, **kwargs)
            raise magpie.Unavailable()
        return original(action, **kwargs)

    monkeypatch.setattr(magpie, "request", delay)
    assert set_limit(teacher, student_a, 800).data["synced"] is not late
    if late:
        assert set_limit(teacher, student_a, 800).status_code == 409
        original("add-key", **attempts[0])
        call_command("hold_codex", "--pending-only", "--confirm")
    assert set_limit(teacher, student_a, 900).data["synced"]
    assert len(attempts) == len(gateway) == 1
    assert check(api(), issue(api(student_a)).data["key"]) == 204


def test_first_quota_write_unconfirmed_requires_reconciliation(api, advisor, student_a, gateway, monkeypatch):
    teacher, student = api(advisor), api(student_a)
    request = magpie.request

    def lost(action="", **kwargs):
        if action == "limit-key":
            raise magpie.Unavailable()
        return request(action, **kwargs)

    monkeypatch.setattr(magpie, "request", lost)
    assert not set_limit(teacher, student_a, 700).data["synced"]
    assert gateway[0]["readOnly"]
    assert issue(student).status_code == 409
    monkeypatch.setattr(magpie, "request", request)
    assert set_limit(teacher, student_a, 300).status_code == 409
    call_command("hold_codex", "--confirm")
    assert set_limit(teacher, student_a, 300).data["synced"]
    assert issue(student).status_code == 201 and len(gateway) == 1


def test_recover_missing_caller_requires_explicit_advisor_and_confirmed_absence(
        api, advisor, student_a, other_advisor, gateway, monkeypatch):
    teacher, student = api(advisor), api(student_a)
    set_limit(teacher, student_a, 500)
    key = issue(student).data["key"]
    before = CodexGrant.objects.get()
    path = f"{BASE}members/{student_a.pk}/"
    body = {"monthly_tokens": 120, "recover": True}

    def recover(client):
        return client.patch(path, body, secure=True, format="json").status_code

    def state():
        return student.get(BASE + "overview/", secure=True).data["members"][0]

    assert recover(teacher) == 409
    with monkeypatch.context() as offline:
        def unavailable():
            raise magpie.Unavailable()
        offline.setattr(magpie, "request", unavailable)
        assert not state()["missing"] and recover(teacher) == 503
    assert check(api(), key) == 204
    gateway.clear()
    assert state()["missing"]
    assert set_limit(teacher, student_a, 120).status_code == 409
    assert recover(student) == 403 and recover(api(other_advisor)) == 404
    assert recover(teacher) == 200
    row = state()
    assert row["reset_at"] and not row["issued"] and not row["missing"] and gateway[0]["readOnly"]
    assert check(api(), key) == 401 and recover(teacher) == 409
    assert issue(student).status_code == 201
    assert gateway[0]["limit"]["tokens"] == 120 and gateway[0]["name"] != before.label
    assert state()["reset_at"] == row["reset_at"]


def test_two_enabled_advisors_only_see_own_group(api, advisor, student_a, other_advisor, other_manager, gateway, settings):
    settings.PHASE_CODEX_GROUPS.append(str(other_advisor.group_id))
    pairs = [(advisor, student_a), (other_advisor, other_manager)]
    for index, (teacher, member) in enumerate(pairs, start=1):
        assert set_limit(api(teacher), member, 1000).status_code == 200
        assert issue(api(member)).status_code == 201
        gateway[-1]["spend"]["month"]["tokens"] = 123 * index
    for index, (teacher, member) in enumerate(pairs, start=1):
        rows = api(teacher).get(BASE + "overview/", secure=True).data["members"]
        assert {r["id"] for r in rows} == set(teacher.group.members.filter(pending=False).values_list("pk", flat=True))
        assert [(r["id"], r["usage"]["month"]["tokens"]) for r in rows if r["usage"]] == [(member.pk, 123 * index)]


def test_two_members_keep_separate_gateway_totals(api, advisor, student_a, student_b, gateway):
    for student in (student_a, student_b):
        set_limit(api(advisor), student, 4000)
        assert issue(api(student)).status_code == 201
    gateway[1]["spend"]["month"]["tokens"] = 500
    for student, expected in [(student_a, 80), (student_b, 500)]:
        rows = api(student).get(BASE + "overview/", secure=True).data["members"]
        assert len(rows) == 1 and rows[0]["usage"]["month"]["tokens"] == expected
