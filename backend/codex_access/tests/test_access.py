import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from threading import Event

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, connections
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from codex_access import magpie, shared
from codex_access.models import CodexGrant
from core import ai_service

from .site import setup_ai, update_ai

BASE = "/api/codex/"
GROUPS = [{"id": "k3v9qa", "name": "Demo", "accounts": ["test/one"]},
          {"id": "p7x2md", "name": "New", "accounts": ["test/two"]}]


@pytest.fixture
def gateway(group, settings, monkeypatch):
    setup_ai(group, pool="Demo")
    keys = []

    def kept(ref):  # like Magpie: a group is named by id or name in any case, and kept by its id
        return "@" + next(g["id"] for g in GROUPS if ref[1:].lower() in (g["id"], g["name"].lower()))

    def fake(action="", **fields):
        secret = ""
        providers = {m.partition("/")[0] for m in ai_service.current().models}
        if action == "models":
            return {"accounts": [{"provider": name} for name in providers]}
        assert action != "models-key"
        if action == "add-key":
            assert fields["readOnly"] is True
            usage = {k: {"calls": 3, "tokens": 80, "cost": .5} for k in ("today", "month", "total")}
            keys.append({"id": secrets.token_hex(12), "spend": usage, **fields})
        elif action:
            key_id = fields.pop("key")
            row = next(k for k in keys if k["id"] == key_id)
            if action == "rotate-key":
                pool = ai_service.current().pool
                assert (row.get("accounts") or []) == ([kept("@" + pool)] if pool else [])
                assert row["mcp"] == ["-"]
                assert row["readOnly"] is False
                secret = secrets.token_hex()
            elif action in ("on-key", "off-key"):
                row["off"] = action == "off-key"
            else:
                if action == "accounts-key":
                    fields["accounts"] = [kept(a) for a in fields["accounts"]]
                row.update(fields)
        return {"keys": keys, "secret": secret, "accountNames": {p + "/one": "hidden" for p in providers},
                "accountGroups": GROUPS}

    monkeypatch.setattr(magpie, "request", fake)
    return keys


def set_limit(client, user, amount):
    return save_quota(client, user, {"period": "month", "amount": amount / 100} if amount else None)


def issue(client, replace=False):
    return client.post(BASE + "key/", {"replace": replace}, format="json", secure=True)


def check(client, key):
    return client.get("/_internal/codex/check/", HTTP_AUTHORIZATION="Bearer " + key).status_code


def test_default_access_does_not_grant_management(api, settings, advisor, other_advisor, manager, student_a, ops, gateway):
    path = BASE + "overview/"
    assert api(ops).get(path, secure=True).status_code == 403
    assert api(other_advisor).get(path, secure=True).status_code == 404
    assert api(student_a).get("/api/auth/me/").data["codex_enabled"]
    assert api(student_a).get(path).status_code == 403
    update_ai(groups=ai_service.current().groups + [str(other_advisor.group_id)])
    assert set_limit(api(other_advisor), student_a, 10).status_code == 404
    assert set_limit(api(student_a), student_a, 10).status_code == 403
    assert set_limit(api(advisor), student_a, -1).status_code == 400
    assert not gateway and not CodexGrant.objects.exists()
    for user in (manager, student_a):
        assert issue(api(user)).status_code == 201
    assert len(gateway) == 2 and all(k["limit"] == {"cost": 10, "period": "month"} for k in gateway)


def test_module_pause_checks_existing_keys(api, ops, advisor, student_a, gateway):
    site, client = api(ops), api(student_a)
    url = "/api/system/modules/"
    set_limit(api(advisor), student_a, 500)
    key = issue(client).data["key"]
    assert check(api(), key) == 204
    assert site.put(url, {"revision": 0, "enabled": ["ai", "reports"]}, format="json").status_code == 200
    assert check(api(), key) == 401 and not client.get("/api/auth/me/").data["codex_enabled"]
    assert client.get(BASE + "overview/", secure=True).status_code == 200
    assert issue(client).status_code == 404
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
    assert gateway[0]["limit"]["cost"] == 100
    assert set_limit(teacher, student_a, 12000).data["synced"]
    assert gateway[0]["limit"]["cost"] == 120
    CodexGrant.objects.update(issued_at=timezone.now() - timedelta(minutes=1))
    new = issue(client, True).data["key"]
    assert new != old and check(api(), new) == 204 and check(api(), old) == 401
    assert len(gateway) == 1 and gateway[0]["id"] == row.caller
    overview = teacher.get(BASE + "overview/", secure=True)
    for private in [old, new, row.digest, row.caller, row.label, ai_service.current().admin_key, "accountNames"]:
        assert private not in overview.content.decode()
    item = next(m for m in overview.data["members"] if m["id"] == student_a.pk)
    assert item["usage"]["today"] == {"calls": 3, "cost": .5}
    assert item["usage"]["month"] == {"calls": 3, "cost": .5}
    assert "suffix" not in item
    own = client.get(BASE + "overview/", secure=True).data["members"]
    assert len(own) == 1 and own[0]["suffix"] == new[-4:]
    assert client.delete(BASE + "key/", secure=True).data["synced"]
    assert check(api(), new) == 401 and not gateway[0].get("off")
    assert check(api(), issue(client).data["key"]) == 204


def test_eligibility_checked_on_each_request(api, advisor, student_a, other_group, settings, gateway):
    set_limit(api(advisor), student_a, 200)
    key = issue(api(student_a)).data["key"]
    update_ai(models=["test/other"])
    assert check(api(), key) == 204
    update_ai(models=["test/model"])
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
    assert issue(api(student_a)).status_code == 404
    update_ai(groups=ai_service.current().groups + [str(other_group.pk)])
    assert check(api(), key) == 401
    new = issue(api(student_a)).data["key"]
    assert check(api(), new) == 204 and check(api(), key) == 401
    assert len(gateway) == 2 and gateway[1]["limit"]["cost"] == 10
    assert CodexGrant.objects.get(group=advisor.group).quota_amount == 200


def test_pause_survives_gateway_failure(api, advisor, student_a, gateway, monkeypatch):
    teacher = api(advisor)
    set_limit(teacher, student_a, 700)
    key = issue(api(student_a)).data["key"]

    def offline(*args, **kwargs):
        raise magpie.Unavailable()

    monkeypatch.setattr(magpie, "request", offline)
    assert set_limit(teacher, student_a, 800).status_code == 503
    assert CodexGrant.objects.get().quota_amount == 700
    assert not teacher.get(BASE + "overview/", secure=True).data["available"]
    assert not set_limit(teacher, student_a, 0).data["synced"]
    assert check(api(), key) == 401
    assert issue(api(student_a)).status_code == 403


@pytest.mark.django_db(transaction=True)
def test_phase_blocks_old_key_before_gateway_reply(api, advisor, student_a, gateway, monkeypatch):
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

    def pause():
        try:
            return set_limit(api(advisor), student_a, 0)
        finally:
            connections.close_all()

    monkeypatch.setattr(magpie, "request", slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(pause)
        try:
            assert waiting.wait(10)
            assert check(api(), key) == 401
        finally:
            resume.set()
        assert result.result(timeout=10).data["synced"]
    assert gateway[0]["off"] and issue(student).status_code == 403


def test_device_revocations_never_disable_shared_caller(api, advisor, student_a, gateway, monkeypatch):
    student = api(student_a)
    set_limit(api(advisor), student_a, 500)
    key = issue(student).data["key"]
    with monkeypatch.context() as patch:
        patch.setattr(magpie, "request", lambda *_a, **_kw: pytest.fail("must not disable the shared key"))
        for _ in range(2):
            assert student.delete(BASE + "key/", secure=True).data["synced"]
    assert check(api(), key) == 401 and not gateway[0].get("off")
    assert check(api(), issue(student).data["key"]) == 204 and len(gateway) == 1


def test_policy_timeout_never_allows_a_later_policy_to_be_overwritten(
        api, advisor, student_a, gateway, monkeypatch):
    failed = "accounts-key"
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
    update_ai(models=["test/new"])
    update_ai(pool="New")
    assert issue(api(student_a)).status_code == 409
    assert set_limit(api(advisor), student_a, 500).status_code == 409
    original(failed, **delayed)
    call_command("hold_codex", "--pending-only", "--confirm")
    assert set_limit(api(advisor), student_a, 500).data["synced"]
    assert issue(api(student_a)).status_code == 201
    assert len(gateway) == 1 and "models" not in gateway[0] and gateway[0]["accounts"] == ["@p7x2md"]


def test_account_group_is_named_in_settings_and_kept_by_its_gateway_id(api, advisor, student_a, gateway, settings):
    student = api(student_a)
    set_limit(api(advisor), student_a, 500)
    update_ai(pool="demo")
    issued = issue(student)
    assert issued.status_code == 201 and gateway[0]["accounts"] == ["@k3v9qa"]
    CodexGrant.objects.update(issued_at=timezone.now() - timedelta(minutes=1))
    update_ai(pool="Typo")
    assert issue(student, True).status_code == 503
    grant = CodexGrant.objects.get()
    assert grant.digest and grant.pending_amount is None and not grant.sync_pending
    update_ai(pool="p7x2md")
    assert issue(student, True).status_code == 503
    assert check(api(), issued.data["key"]) == 401


def test_pool_must_cover_all_providers_before_issuing_and_on_each_request(
        api, advisor, student_a, gateway, settings, monkeypatch):
    update_ai(models=["test/model", "second/other"])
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
    for invalid in ([], ["test/one"], ["test/one", "second/"], ["second/!two", "test/one"],
                    ["test/one", "second/nested/user"], None):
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
    gateway[0]["models"] = ["extra/model"]
    assert check(api(), key) == 204


def test_new_provider_blocks_both_channels_until_covered(api, advisor, student_a, student_b, gateway, monkeypatch):
    student = api(student_a)
    set_limit(api(advisor), student_a, 500)
    key = issue(student).data["key"]
    original = magpie.request
    current = [{"provider": "test"}]

    def updated(action="", **fields):
        if action == "models":
            return {"accounts": current}
        return {**original(action, **fields), "accountNames": {"test/one": "hidden", "new/two": "hidden"}}

    monkeypatch.setattr(magpie, "request", updated)
    assert check(api(), key) == 204  # the second provider is disabled
    current.append({"provider": "new"})
    assert check(api(), key) == 403
    set_limit(api(advisor), student_b, 500)
    assert issue(api(student_b)).status_code == 503
    monkeypatch.setattr(magpie, "catalog", lambda _: [])
    assert student.post("/api/ai/catalog/", {}, format="json").status_code == 503
    monkeypatch.setitem(GROUPS[0], "accounts", ["test/one", "new/two"])
    assert check(api(), key) == 204
    assert student.post("/api/ai/catalog/", {}, format="json").status_code == 200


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
    assert response.status_code == 503 and response.data["code"] == "codex_gateway_unavailable"
    grant = CodexGrant.objects.get()
    assert not grant.digest and grant.sync_pending and grant.pending_amount == 0


@pytest.mark.parametrize("scoped", [True, False])
def test_gateway_read_is_only_required_for_valid_scoped_requests(
        api, advisor, student_a, gateway, settings, monkeypatch, scoped):
    if not scoped:
        update_ai(pool="")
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
    original = magpie.request

    def drop_reply(action="", **kwargs):
        if late and action == "rotate-key":
            raise magpie.Unavailable()
        result = original(action, **kwargs)
        if action == "rotate-key":
            raise magpie.Unavailable()
        return result

    monkeypatch.setattr(magpie, "request", drop_reply)
    assert issue(student).status_code == 503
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
    assert CodexGrant.objects.get().pending_amount == 0 and issue(api(student_a)).status_code == 409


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
    assert row.digest is None and row.pending_amount is None


def test_offline_reconciliation_of_uncertain_keys_preserves_other_members(api, advisor, student_a, student_b, gateway):
    for student in [student_a, student_b]:
        set_limit(api(advisor), student, 100)
    other = issue(api(student_b)).data["key"]
    CodexGrant.objects.filter(member=student_a).update(pending_amount=0, sync_pending=True)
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
    gateway[0]["limit"]["cost"] = 90
    assert check(api(), key) == 401 and issue(student).status_code == 409
    assert set_limit(teacher, student_a, 900).data["synced"]
    assert gateway[0]["limit"]["cost"] == 9
    assert check(api(), key) == 401 and check(api(), issue(student).data["key"]) == 204


def test_invalid_usage_is_unknown():
    assert magpie.usage({"spend": {"today": {"calls": 1}}}) is None
    assert magpie.usage({"spend": {"month": {"calls": True, "tokens": -1}}}) is None


def test_disable_while_checking_the_gateway_prevents_issue(api, advisor, ops, student_a, gateway, monkeypatch):
    set_limit(api(advisor), student_a, 500)
    client = api(student_a)
    key = issue(client).data["key"]
    CodexGrant.objects.update(issued_at=timezone.now() - timedelta(minutes=1))

    def pause(_):
        result = api(ops).put("/api/system/modules/", {"revision": 0, "enabled": []}, format="json")
        assert result.status_code == 200
        return True

    monkeypatch.setattr(magpie, "pool_allows", pause)
    assert issue(client, True).status_code == 404
    assert check(api(), key) == 401


@pytest.mark.parametrize("platform,route,filename,setting,limit", [
    ("windows", "assistant/", "PhaseCodex.exe", "PHASE_CODEX_HELPER", 4),
    ("mac", "assistant/mac/", "PhaseCodex.zip", "PHASE_CODEX_MAC_HELPER", 16),
])
def test_helper_is_a_generic_download_independent_of_personal_keys(
        api, advisor, student_a, student_b, other_advisor, ops, gateway, settings, tmp_path,
        platform, route, filename, setting, limit):
    # A previous install may still mount an old helper alongside the restore marker.
    settings.PHASE_CODEX_DIR = tmp_path / "codex"
    settings.PHASE_CODEX_DIR.mkdir()
    (settings.PHASE_CODEX_DIR / filename).write_bytes(b"old helper")
    settings.PHASE_CODEX_HELPER = tmp_path / "PhaseCodex.exe"
    settings.PHASE_CODEX_MAC_HELPER = tmp_path / "PhaseCodex.zip"
    path = getattr(settings, setting)
    client = api(student_a)
    url = BASE + route
    for binary in (None, b"", bytes(limit * 1024 * 1024 + 1)):
        if binary is not None:
            path.write_bytes(binary)
        assert not client.get(BASE + "overview/", secure=True).data[platform]
        assert client.get(url, secure=True).status_code == 404
    if os.name == "posix":  # Windows developers may not have permission to create symlinks.
        path.unlink()
        path.symlink_to(settings.PHASE_CODEX_DIR / filename)
        assert not client.get(BASE + "overview/", secure=True).data[platform]
        assert client.get(url, secure=True).status_code == 404
        path.unlink()
    path.write_bytes(b"test helper")
    info = client.get(BASE + "overview/", secure=True).data
    assert info[platform] and not info["windows" if platform == "mac" else "mac"]
    assert api().get(url, secure=True).status_code in (401, 403)
    assert api(other_advisor).get(url, secure=True).status_code == 404
    assert api(ops).get(url, secure=True).status_code == 403
    assert client.get(url).status_code == 403
    package = client.get(url, secure=True)
    assert package.status_code == 200 and "no-store" in package["Cache-Control"]
    assert b"".join(package.streaming_content) == b"test helper"
    assert not CodexGrant.objects.exists()
    set_limit(api(advisor), student_a, 500)
    key = issue(client).data["key"]
    for user in (student_a, student_b, student_a):
        response = api(user).get(url, secure=True)
        assert response.status_code == 200 and filename in response["Content-Disposition"]
        assert b"".join(response.streaming_content) == b"test helper"
    assert check(api(), key) == 204
    assert CodexGrant.objects.count() == 1
    assert "models" not in client.get(BASE + "overview/", secure=True).data
    assert client.post(BASE + "setup/", secure=True).status_code == 404
    assert client.post(BASE + "activate/", secure=True).status_code == 404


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
    assert gateway[0]["limit"]["cost"] == 4
    grant = CodexGrant.objects.get()
    assert grant.quota_amount == 400 and grant.sync_pending is not readable
    assert check(api(), key) == (204 if readable else 401)
    if not readable:
        assert issue(student, True).status_code == 409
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
    assert len(writes) == 2 and gateway[0]["limit"]["cost"] == 0.9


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
    assert gateway[0]["limit"]["cost"] == 8
    saved = CodexGrant.objects.get()
    assert saved.sync_pending and saved.pending_amount == 800
    assert check(api(), key) == 401 and issue(student, True).status_code == 409
    assert set_limit(teacher, student_a, 90).data["synced"]
    assert gateway[0]["limit"]["cost"] == 0.9 and check(api(), key) == 204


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
    assert not set_limit(teacher, student_a, 0).data["synced"]
    assert check(api(), key) == 401 and issue(student).status_code == 403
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
    assert list(CodexGrant.objects.values_list("pending_amount", flat=True)) == [0, 0]
    assert CodexGrant().pending_amount is None


def test_unmatched_restore_blocks_even_first_grant(api, advisor, student_a, gateway, tmp_path, settings):
    teacher = api(advisor)
    settings.PHASE_CODEX_DIR = tmp_path
    marker = tmp_path / "reconcile"
    marker.mkdir()
    assert api(student_a).get(BASE + "overview/", secure=True).data["members"][0]["operator_required"]
    assert not api(student_a).get("/api/ai/overview/").data["enabled"]
    assert api(student_a).post("/api/ai/catalog/").status_code == 409
    assert issue(api(student_a)).status_code == 409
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
    CodexGrant.objects.update(pending_amount=0, sync_pending=True)
    assert student.get(BASE + "overview/", secure=True).data["members"][0]["operator_required"]
    assert set_limit(teacher, student_a, 90).status_code == 409
    assert set_limit(teacher, student_a, 0).status_code == 200
    assert set_limit(teacher, student_a, 90).status_code == 409
    gateway[0]["limit"]["cost"] = 8
    call_command("hold_codex", "--confirm")
    assert not student.get(BASE + "overview/", secure=True).data["members"][0]["operator_required"]
    assert set_limit(teacher, student_a, 90).data["synced"]
    assert gateway[0]["limit"]["cost"] == 0.9 and issue(student).status_code == 201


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


@pytest.mark.django_db(transaction=True)
def test_first_use_respects_pause_and_never_starts_a_second_budget(api, advisor, student_a, gateway, monkeypatch):
    waiting, resume = Event(), Event()
    sync = shared.sync_limit

    def slow(grant):
        waiting.set()
        assert resume.wait(10)
        return sync(grant)

    def first():
        try:
            return issue(api(student_a)).status_code
        finally:
            connections.close_all()

    monkeypatch.setattr(shared, "sync_limit", slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(first)
        try:
            assert waiting.wait(10)
            assert api(student_a).post("/api/ai/catalog/").status_code == 403
            assert set_limit(api(advisor), student_a, 0).data["synced"]
        finally:
            resume.set()
        assert result.result(timeout=10) == 503
    assert not gateway and CodexGrant.objects.get().quota_amount == 0
    assert issue(api(student_a)).status_code == 403


@pytest.mark.parametrize("default", [False, True])
def test_first_quota_write_unconfirmed_requires_reconciliation(api, advisor, student_a, gateway, monkeypatch, default):
    teacher, student = api(advisor), api(student_a)
    request = magpie.request

    def lost(action="", **kwargs):
        if action == "limit-key":
            raise magpie.Unavailable()
        return request(action, **kwargs)

    monkeypatch.setattr(magpie, "request", lost)
    if default:
        assert issue(student).status_code == 503
        assert not student.get("/api/ai/overview/").data["enabled"]
    else:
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
    body = {"quota": {"amount": 1.20, "period": "month"}, "revision": before.changed_at.isoformat(), "recover": True}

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
    assert gateway[0]["limit"]["cost"] == 1.2 and gateway[0]["name"] != before.label
    assert state()["reset_at"] == row["reset_at"]


def test_two_enabled_advisors_only_see_own_group(api, advisor, student_a, other_advisor, other_manager, gateway, settings):
    update_ai(groups=ai_service.current().groups + [str(other_advisor.group_id)])
    pairs = [(advisor, student_a), (other_advisor, other_manager)]
    for index, (teacher, member) in enumerate(pairs, start=1):
        assert set_limit(api(teacher), member, 1000).status_code == 200
        assert issue(api(member)).status_code == 201
        gateway[-1]["spend"]["month"]["calls"] = 123 * index
    for index, (teacher, member) in enumerate(pairs, start=1):
        rows = api(teacher).get(BASE + "overview/", secure=True).data["members"]
        assert {r["id"] for r in rows} == set(teacher.group.members.filter(pending=False).values_list("pk", flat=True))
        assert [(r["id"], r["usage"]["month"]["calls"]) for r in rows if r["usage"]] == [(member.pk, 123 * index)]


def test_two_members_keep_separate_gateway_totals(api, advisor, student_a, student_b, gateway):
    for student in (student_a, student_b):
        set_limit(api(advisor), student, 4000)
        assert issue(api(student)).status_code == 201
    gateway[1]["spend"]["month"]["calls"] = 500
    for student, expected in [(student_a, 3), (student_b, 500)]:
        rows = api(student).get(BASE + "overview/", secure=True).data["members"]
        assert len(rows) == 1 and rows[0]["usage"]["month"]["calls"] == expected


@pytest.mark.django_db(transaction=True)
def test_key_budget_upgrade_preserves_legacy_keys_and_downgrade_pauses_new_units(advisor, student_a):
    executor = MigrationExecutor(connection)
    current = executor.loader.graph.leaf_nodes()
    previous = [("codex_access", "0004_handoff")]
    existing = secrets.token_hex()
    try:
        old = executor.migrate(previous).apps.get_model("codex_access", "CodexGrant")
        old.objects.create(group_id=advisor.group_id, member_id=advisor.pk, changed_by_id=advisor.pk,
                           monthly_tokens=700, digest=existing)
        MigrationExecutor(connection).migrate(current)
        grant = CodexGrant.objects.get()
        assert (grant.quota_amount, grant.quota_period, grant.digest) == (700, "", existing)
        CodexGrant.objects.create(group=advisor.group, member=student_a, changed_by=advisor, quota_amount=700,
                                  quota_period="week", digest=secrets.token_hex())
        old = MigrationExecutor(connection).migrate(previous).apps.get_model("codex_access", "CodexGrant")
        assert old.objects.get(member_id=advisor.pk).digest == existing
        paused = old.objects.get(member_id=student_a.pk)
        assert not paused.monthly_tokens and not paused.digest and not paused.ticket_digest
        assert paused.unconfirmed_tokens == 0 and paused.sync_pending
    finally:
        MigrationExecutor(connection).migrate(current)


def save_quota(client, member, quota, **extra):
    path = BASE + "members/" + str(member.pk) + "/"
    grant = CodexGrant.objects.filter(group=member.group, member=member).first()
    data = {"revision": grant.changed_at.isoformat() if grant else None, **extra}
    data.update({"quota": quota} if quota is not None else {"enabled": False})
    return client.patch(path, data, format="json", secure=True)


@pytest.mark.parametrize("period", ["week", "month"])
def test_budget_switches_preserve_caller_and_key(api, advisor, student_a, gateway, period):
    amount = 12.34
    teacher, student = api(advisor), api(student_a)
    set_limit(teacher, student_a, 300)
    key = issue(student).data["key"]
    caller = gateway[0]["id"]
    quota = {"period": period, "amount": amount}
    assert save_quota(teacher, student_a, quota).data["synced"]
    assert len(gateway) == 1 and gateway[0]["id"] == caller
    assert gateway[0]["limit"] == {"period": period, "cost": amount}
    assert check(api(), key) == 204
    reset = timezone.now() + timedelta(days=2)
    gateway[0]["used"] = {"period": period, "reset": reset.isoformat(), "tokens": 170, "cost": .021}
    row = student.get(BASE + "overview/", secure=True).data["members"][0]
    assert row["quota"] == {**quota, "used": gateway[0]["used"]["cost"], "reset": reset}
    assert "monthly_tokens" not in row
    stale = save_quota(teacher, student_a, quota, revision=None)
    assert stale.status_code == 409 and stale.data["code"] == "grant_changed"
    assert save_quota(teacher, student_a, None).data["synced"]
    assert check(api(), key) == 401 and gateway[0]["off"]
    assert save_quota(teacher, student_a, quota).data["synced"]
    assert check(api(), key) == 401
    assert issue(student).status_code == 201 and gateway[0]["id"] == caller


def test_new_budget_validation_and_scope(api, manager, advisor, other_advisor, student_a, settings, gateway):
    weekly = {"period": "week", "amount": 5}
    update_ai(groups=ai_service.current().groups + [str(other_advisor.group_id)])
    assert save_quota(api(student_a), student_a, weekly).status_code == 403
    assert save_quota(api(other_advisor), student_a, weekly).status_code == 404
    for invalid in ({"amount": v} for v in (False, 0, -1, "0.001", "NaN", None)):
        assert save_quota(api(advisor), student_a, {**weekly, **invalid}).status_code == 400
    for invalid in ({"period": "year"}, {"unit": "other"}, {"unit": "tokens", "amount": 15}):
        assert save_quota(api(advisor), student_a, {**weekly, **invalid}).status_code == 400
    assert save_quota(api(advisor), student_a, weekly, monthly_tokens=9).status_code == 400
    assert not gateway and not CodexGrant.objects.exists()
    assert save_quota(api(manager), student_a, weekly).data["synced"]
    assert issue(api(student_a)).status_code == 201
    rows = api(manager).get(BASE + "overview/", secure=True).data["members"]
    row = next(m for m in rows if m["id"] == student_a.pk)
    assert row["issued"] and row["quota"]["amount"] == 5 and not {"suffix", "key", "setup_pending"}.intersection(row)
    assert api(advisor).patch(f"{BASE}members/{student_a.pk}/", {"monthly_tokens": 3}, format="json", secure=True).status_code == 400
    assert gateway[0]["limit"] == {"period": "week", "cost": 5}


def test_late_budget_requires_original_period_and_unit_even_after_pause(api, advisor, student_a, gateway, monkeypatch):
    teacher = api(advisor)
    set_limit(teacher, student_a, 800)
    weekly = {"period": "week", "amount": 8}
    with monkeypatch.context() as failure:
        failure.setattr(magpie, "write_limit", lambda grant: False)
        assert not save_quota(teacher, student_a, weekly).data["synced"]
    assert save_quota(teacher, student_a, None).status_code == 200
    for wrong in ({"period": "month", "tokens": 800}, {"period": "week", "tokens": 800},
                  {"period": "month", "cost": 8}, {"period": "week", "cost": 8, "tokens": 800}):
        gateway[0]["limit"] = wrong
        assert save_quota(teacher, student_a, None).status_code == 200
        assert save_quota(teacher, student_a, weekly).status_code == 409
    gateway[0]["limit"] = {"period": "week", "cost": 8}
    assert save_quota(teacher, student_a, {**weekly, "amount": 2.5}).data["synced"]
    assert gateway[0]["limit"] == {"period": "week", "cost": 2.5}


def test_unknown_cost_or_week_has_no_fabricated_usage(api, advisor, student_a, gateway):
    budget = {"period": "week", "amount": .01}
    assert save_quota(api(advisor), student_a, budget).data["synced"]
    entry = gateway[0]
    del entry["spend"]["month"]["cost"]
    entry["spend"]["today"]["cost"] = -1
    entry["used"] = {"period": "month", "cost": 1.5}
    row = api(student_a).get(BASE + "overview/", secure=True).data["members"][0]
    assert row["usage"]["month"]["cost"] is None and row["usage"]["today"]["cost"] is None
    assert row["quota"] == {**budget, "used": None, "reset": None}
    entry["used"] = {"period": "week", "cost": float("nan"), "reset": "2027-15-45T01:00:00Z"}
    row = api(student_a).get(BASE + "overview/", secure=True).data["members"][0]
    assert row["quota"]["reset"] is None and row["quota"]["used"] is None
