import secrets
from datetime import timedelta

import pytest
from django.utils import timezone

from codex_access import magpie
from codex_access.models import CodexGrant, Handoff
from codex_access.views import PerGroup, digest

BASE = "/api/codex/handoffs/"


@pytest.fixture
def owner(settings, group, advisor, student_a, api):
    settings.PHASE_CODEX_MODELS = ["test/model"]
    settings.PHASE_CODEX_ADMIN_KEY = secrets.token_hex()
    settings.PHASE_CODEX_GROUPS = settings.PHASE_CODEX_HANDOFF_GROUPS = [str(group.pk)]
    settings.PHASE_CODEX_GATEWAY = "https://gateway.invalid/v1"
    CodexGrant.objects.create(group=group, member=student_a, changed_by=advisor, monthly_tokens=5000,
                              digest=digest(secrets.token_hex()), policy=magpie.policy(), issued_at=timezone.now())
    return api(student_a)


def create(owner, label="办公室"):
    return owner.post(BASE, {"label": label}, format="json", secure=True)


def poll(api, path, key, **data):
    return api().post(path + "agent/", data, format="json", secure=True, HTTP_AUTHORIZATION="Bearer " + key)


def connect(owner, api):
    response = create(owner)
    assert response.status_code == 201 and "no-store" in response["Cache-Control"]
    path = BASE + str(response.data["id"]) + "/"
    ticket = response.data["ticket"]
    assert ticket not in str(Handoff.objects.get(pk=response.data["id"]).__dict__)
    assert poll(api, path, ticket).status_code == 403
    accepted = poll(api, path, ticket, claim=True)
    assert accepted.status_code == 200 and "no-store" in accepted["Cache-Control"]
    assert poll(api, path, ticket, claim=True).status_code == 403
    return path, accepted.data["token"]


@pytest.mark.parametrize("url", [BASE, "/api/codex/setup/"])
def test_pausing_after_permission_check_cannot_leave_a_new_ticket(owner, api, ops, monkeypatch, url):
    initial = PerGroup.initial

    def pause(view, *args, **kwargs):
        initial(view, *args, **kwargs)
        assert api(ops).put("/api/system/modules/", {"revision": 0, "enabled": []}, format="json").status_code == 200

    monkeypatch.setattr(PerGroup, "initial", pause)
    response = owner.post(url, {"label": "桌面", "replace": True}, format="json", secure=True)
    assert response.status_code == 404 and response.data["code"] == "module_disabled"
    assert not Handoff.objects.exists() and not CodexGrant.objects.get().ticket_digest


def test_closing_handoff_ends_old_connections_without_revoking_local_access(owner, api, ops):
    path, token = connect(owner, api)
    client = api(ops)
    url = "/api/system/modules/"
    assert client.put(url, {"revision": 0, "enabled": ["codex"]}, format="json").status_code == 200
    assert owner.get(BASE, secure=True).status_code == 404
    assert owner.get("/api/auth/me/").data["codex_enabled"]
    assert not Handoff.objects.exists()
    assert client.put(url, {"revision": 1, "enabled": ["codex", "handoff"]}, format="json").status_code == 200
    assert poll(api, path, token).status_code == 403
    assert create(owner).status_code == 201


def test_connector_verifies_size_and_credential_before_parsing_json(owner, api):
    path, token = connect(owner, api)

    def send(key, body):
        return api().post(path + "agent/", body, content_type="application/json", secure=True,
                          HTTP_AUTHORIZATION="Bearer " + key).status_code

    assert send(secrets.token_urlsafe(32), b"{") == 403
    assert send(token, b"x" * (34 * 1024 + 1)) == 413
    assert send(token, b"{") == 400
    CodexGrant.objects.update(unconfirmed_tokens=0)
    assert send(token, b"{") == 403
    assert create(owner).status_code == 404


def test_only_owner_and_paired_computer_can_read_or_send(owner, api, advisor, manager, student_b, other_advisor):
    path, token = connect(owner, api)
    other, second = connect(owner, api)
    image, message = secrets.token_urlsafe(80), secrets.token_urlsafe(68)
    assert poll(api, other, token).status_code == 403
    assert poll(api, path, token, snapshot=image).status_code == 200
    pk = path.split("/")[-2]
    url = BASE + "?device=" + pk
    assert len(owner.get(BASE, secure=True).data) == 2
    assert image not in owner.get(BASE, secure=True).content.decode()
    result = owner.get(url, secure=True)
    assert image in result.content.decode() and token not in result.content.decode()
    selected = next(row for row in result.data if str(row["id"]) == pk)
    same = url + "&since=" + selected["version"]
    unchanged = owner.get(same, secure=True)
    assert selected["version"] and image not in unchanged.content.decode()
    assert next(row for row in unchanged.data if str(row["id"]) == pk)["online"]
    updated = secrets.token_urlsafe(90)
    assert poll(api, path, token, snapshot=updated).status_code == 200
    assert updated in owner.get(same, secure=True).content.decode()
    for user in (advisor, manager, student_b, other_advisor):
        client = api(user)
        assert image not in client.get(url, secure=True).content.decode()
        assert client.post(path, {"command": message}, format="json", secure=True).status_code == 404
        assert client.delete(path, secure=True).status_code == 404
    assert owner.post(path, {"command": message}, format="json", secure=True).status_code == 202
    assert owner.post(path, {"command": message}, format="json", secure=True).status_code == 409
    assert poll(api, other, second).data["command"] == ""
    assert poll(api, path, token).data["command"] == message
    assert poll(api, path, token).data["command"] == ""
    assert owner.delete(path, secure=True).status_code == 204
    assert poll(api, path, token).status_code == 403
    assert poll(api, other, second, close=True).status_code == 204
    assert not Handoff.objects.exists()


def test_mailbox_limits_and_expiry(owner, api):
    assert create(owner, " ").status_code == 400
    assert create(owner, "x" * 33).status_code == 400
    path, token = connect(owner, api)
    assert poll(api, path, token, snapshot="x" * 32769).status_code == 400
    assert owner.post(path, {"command": "method"}, format="json", secure=True).status_code == 400
    assert owner.post(path, {"command": "A" * 80}, format="json", secure=True).status_code == 202
    past = timezone.now() - timedelta(minutes=1)
    Handoff.objects.update(pending_until=past)
    assert poll(api, path, token).data["command"] == ""
    Handoff.objects.update(seen_at=timezone.now() - timedelta(seconds=15))
    assert owner.post(path, {"command": "A" * 80}, format="json", secure=True).status_code == 409
    Handoff.objects.update(seen_at=past)
    assert poll(api, path, token).status_code == 403
    for _ in range(4):
        row = create(owner)
        assert row.status_code == 201
    assert create(owner).status_code == 409
    Handoff.objects.update(expires_at=past)
    assert poll(api, BASE + str(row.data["id"]) + "/", row.data["ticket"], claim=True).status_code == 403
    assert create(owner).status_code == 201
    assert Handoff.objects.count() == 1


@pytest.mark.parametrize("reason", ["pause", "rotate", "disabled", "hold", "policy", "password", "ban", "group"])
def test_permissions_are_checked_on_every_exchange(owner, api, settings, student_a, other_group, reason):
    path, token = connect(owner, api)
    if reason == "pause":
        CodexGrant.objects.update(monthly_tokens=0)
    elif reason == "rotate":
        CodexGrant.objects.update(issued_at=timezone.now() + timedelta(seconds=10), digest=secrets.token_hex())
    elif reason == "disabled":
        settings.PHASE_CODEX_HANDOFF_GROUPS = []
        assert owner.get(BASE, secure=True).status_code == 404
    elif reason == "hold":
        CodexGrant.objects.update(sync_pending=True)
    elif reason == "policy":
        settings.PHASE_CODEX_MODELS = ["test/changed"]
    else:
        if reason == "group":
            student_a.group = other_group
        elif reason == "ban":
            student_a.is_active = False
        else:
            student_a.must_change_password = True
        student_a.save()
    assert poll(api, path, token).status_code == 403
    result = owner.get(BASE, secure=True)
    assert result.status_code in (403, 404) or result.data == []
