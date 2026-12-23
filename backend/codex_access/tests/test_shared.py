import json
import secrets
import uuid
from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from assistant import gateway as chat
from assistant.models import Access
from codex_access import magpie
from codex_access.models import CodexGrant
from core import ai_gateway, ai_service
from core.models import ModuleSettings

from .test_access import BASE, gateway, issue, save_quota

MODELS = "/api/ai/management/models/"
SERVICE = "/api/system/ai/"
BUDGET = {"amount": 8, "period": "week"}
MODEL = "test/model"


@pytest.fixture
def site(api, ops, group, gateway, monkeypatch):
    return configure(api, ops, group, monkeypatch)


def catalog(monkeypatch, *models):
    monkeypatch.setattr("system.ai_checks.catalog", lambda service, admin: {"status": "ok", "models": list(models)})


def configure(api, ops, group, monkeypatch):
    catalog(monkeypatch, MODEL)
    config = {
        "revision": 0, "url": ai_service.LOCAL, "web_key": "", "admin_key": secrets.token_hex(),
        "groups": [str(group.pk)], "handoff_groups": [],
        "pool": "Demo", "search": False,
    }
    result = api(ops).put(SERVICE, config, format="json", secure=True)
    assert result.status_code == 200 and not result.data["has_web_key"]
    assert result.data["options"]["models"] == [MODEL]
    assert ai_service.current().models == [MODEL]
    return config


@pytest.fixture
def requests(monkeypatch):
    received = []

    @contextmanager
    def post(url, data, content_type, key, managed, *args, session=None):
        received.append(key)
        response = BytesIO(b'data: {"type":"response.output_text.delta","delta":"ok"}\n\n'
                           b'data: {"type":"response.completed","response":{"usage":{}}}\n\n')
        response.status = 200
        response.getheader = lambda *args: "text/event-stream"
        yield response

    monkeypatch.setattr(chat, "post", post)
    monkeypatch.setattr(ai_gateway, "exchange", post)
    return received


def send(client, model=MODEL, files=()):
    response = client.post("/api/ai/send/", {
        "model": model, "request_id": str(uuid.uuid4()), "question": "ok", "files": files,
    }, format="json", secure=True)
    if response.streaming:
        assert [json.loads(line) for line in response.streaming_content][-1]["state"] == "done"
    return response.status_code


def route(api, key, *, internal=False):
    url = "/_internal/codex/check/" if internal else BASE + "check/"
    return api().get(url, HTTP_AUTHORIZATION="Bearer " + key, HTTP_X_PHASE_ROUTING="1", HTTP_X_PHASE_EXCHANGE="1")


@pytest.mark.parametrize("first", ["web", "device", "file", "catalog"])
def test_initial_monthly_budget_is_shared_on_first_use(first, site, api, manager, student_a, gateway, requests, monkeypatch):
    student, admin = api(student_a), api(manager)
    assert student.get("/api/ai/overview/").data["enabled"]
    overview = admin.get(BASE + "overview/", secure=True)
    row = next(r for r in overview.data["members"] if r["id"] == student_a.pk)
    assert row["enabled"] and row["revision"] is None and not row["issued"]
    assert row["quota"] == {"amount": 10, "period": "month", "used": 0, "reset": None}
    lookup = {"existing_only": True}
    assert student.post("/api/ai/catalog/", lookup, format="json").data == []
    assert admin.post("/api/ai/catalog/", lookup, format="json").data == []
    assert not CodexGrant.objects.exists() and not gateway
    monkeypatch.setattr(magpie, "catalog", lambda key: [{"id": MODEL}])
    if first == "web":
        assert send(student) == 200
    if first == "file":
        assert student.post("/api/ai/files/", {"file": SimpleUploadedFile("note.txt", b"ok")}).status_code == 201
    if first == "catalog":
        assert student.post("/api/ai/catalog/").data == [{"id": MODEL}]
    key = issue(student).data["key"]
    assert student.post("/api/ai/catalog/", lookup, format="json").data == [{"id": MODEL}]
    assert send(student) == 200
    web_key = requests[-1]
    auth = route(api, key, internal=True)
    assert auth.status_code == 204 and auth["X-Phase-Route"].endswith("/api/codex/relay/")
    assert auth["X-Phase-Authorization"] == "Bearer " + key
    relayed = api().post(BASE + "relay/", {"model": MODEL}, format="json", secure=True, HTTP_AUTHORIZATION="Bearer " + key)
    assert relayed.status_code == 200 and b"completed" in b"".join(relayed.streaming_content)
    assert requests[-1] == web_key
    assert len(gateway) == 1 and gateway[0]["limit"] == {"period": "month", "cost": 10}
    assert CodexGrant.objects.get().quota_amount == 1000
    assert admin.patch(BASE + f"members/{student_a.pk}/", {"revision": None, "quota": BUDGET},
                       secure=True, format="json").status_code == 409
    assert save_quota(admin, student_a, BUDGET).data["synced"]
    assert send(student) == 200
    assert len(gateway) == 1 and gateway[0]["limit"] == {"period": "week", "cost": 8}


def test_default_follows_approval_and_respects_pause_before_first_use(
    site, api, manager, student_a, student_b, gateway, requests,
):
    from core.models import AdminEvent

    admin = api(manager)
    for member in (student_a, student_b):
        member.is_active = False
        member.pending = True
        member.save()

    def approved():
        rows = admin.get(BASE + "overview/", secure=True).data["members"]
        return {r["id"] for r in rows if r["enabled"]}

    assert not {student_a.pk, student_b.pk} & approved()
    assert issue(api(student_a)).status_code == 403
    assert admin.post("/api/members/approve/", {"ids": [student_a.pk]}, format="json").data == {"count": 1}
    student_a.refresh_from_db()
    assert student_a.pk in approved() and student_b.pk not in approved()
    assert not gateway and not CodexGrant.objects.exists()
    assert send(api(student_a)) == 200
    assert admin.post("/api/members/approve/", {"ids": [student_b.pk]}, format="json").data == {"count": 1}
    student_b.refresh_from_db()
    assert student_b.pk in approved()
    assert save_quota(admin, student_b, None).data["synced"]
    event = AdminEvent.objects.get(action="budget", target_id=student_b.pk)
    assert {"field": "授权", "old": "启用", "new": "停用"} in event.changes
    assert student_b.pk not in approved()
    paused = api(student_b).get(BASE + "overview/", secure=True).data["members"][0]
    assert not paused["enabled"] and paused["quota"]["amount"] == 0
    assert send(api(student_b)) == 403 and issue(api(student_b)).status_code == 403
    assert len(gateway) == 1


@pytest.mark.parametrize("first", ["web", "device"])
def test_shared_caller_and_device_lifecycle(first, site, api, manager, student_a, group, gateway, requests):
    admin, student = api(manager), api(student_a)
    assert "ai_unified" not in student.get("/api/auth/me/").data
    Access.objects.create(group=group, member=student_a, changed_by=manager, enabled=False, monthly_requests=1)
    assert save_quota(admin, student_a, None).data["synced"]
    assert send(student) == 403
    assert admin.patch(BASE + f"members/{student_a.pk}/", {"monthly_tokens": 123}, secure=True, format="json").status_code == 400
    assert save_quota(admin, student_a, BUDGET).data["synced"]
    assert admin.patch(f"/api/ai/members/{student_a.pk}/", {"enabled": False}, format="json").status_code == 404
    if first == "web":
        assert send(student) == 200
        assert not CodexGrant.objects.get().digest
    key = issue(student).data["key"]
    file = student.post("/api/ai/files/", {"file": SimpleUploadedFile("note.txt", b"test")}, format="multipart")
    assert file.status_code == 201
    assert send(student, files=[file.data["id"]]) == 200
    assert send(student) == 200
    assert len(gateway) == 1 and gateway[0]["limit"] == {"period": "week", "cost": 8}
    secret = requests[0]
    assert secret not in (key, site["admin_key"]) and set(requests) == {secret}
    assert secret not in CodexGrant.objects.get().sealed_key
    for values in gateway[0]["spend"].values():
        del values["tokens"]
    stats = student.get(BASE + "overview/", secure=True).data["members"][0]["usage"]
    assert stats["month"] == {"cost": .5, "calls": 3}
    public = route(api, key)
    assert public.status_code == 204 and "X-Phase-Authorization" not in public
    internal = route(api, key, internal=True)
    assert internal["X-Phase-Route"].endswith("/api/codex/relay/") and internal["X-Phase-Authorization"] == "Bearer " + key
    relayed = api().post(BASE + "relay/", {"model": MODEL}, format="json", secure=True, HTTP_AUTHORIZATION="Bearer " + key)
    assert relayed.status_code == 200 and b"completed" in b"".join(relayed.streaming_content) and requests[-1] == secret
    assert route(api, secret).status_code == 401
    for url in (BASE + "overview/", "/api/ai/overview/", "/api/ai/usage/", MODELS):
        body = admin.get(url, secure=True).content
        assert all(v.encode() not in body for v in (secret, key, site["admin_key"]))
        assert b"tokens" not in body
    assert save_quota(admin, student_a, {**BUDGET, "amount": 15}).data["synced"]
    CodexGrant.objects.update(issued_at=timezone.now() - timezone.timedelta(minutes=1))
    new = issue(student, replace=True).data["key"]
    assert route(api, key).status_code == 401
    assert route(api, new, internal=True)["X-Phase-Authorization"] == "Bearer " + new
    relayed = api().post(BASE + "relay/", {"model": MODEL}, format="json", secure=True, HTTP_AUTHORIZATION="Bearer " + new)
    assert relayed.status_code == 200 and b"completed" in b"".join(relayed.streaming_content) and requests[-1] == secret
    assert student.delete(BASE + "key/", secure=True).data["synced"]
    assert route(api, new).status_code == 401 and send(student) == 200 and requests[-1] == secret
    assert save_quota(admin, student_a, None).data["synced"]
    assert send(student) == 403 and gateway[0]["off"]
    assert issue(student).status_code == 403


def test_shared_web_only_and_model_scope(site, api, manager, other_manager, student_a, gateway, requests, ops):
    admin, student = api(manager), api(student_a)
    for actor in (student, admin, api(other_manager)):
        assert actor.get(MODELS, secure=True).status_code == 404
        assert actor.put(MODELS, {"selected": [MODEL]}, format="json", secure=True).status_code == 404
    assert api(ops).put("/api/system/modules/", {"revision": 1, "enabled": ["ai"]}, format="json").status_code == 200
    assert save_quota(admin, student_a, BUDGET).data["synced"]
    assert send(student) == 200 and len(requests) == 1
    assert issue(student).status_code == 404
    assert send(student, "test/other") == 200 and len(requests) == 2
    assert api(ops).put("/api/system/modules/", {"revision": 2, "enabled": []}, format="json").status_code == 200
    assert admin.get(MODELS, secure=True).status_code == 404
    assert admin.get(BASE + "overview/", secure=True).status_code == 404


def test_shared_remote_stream_uses_member_only(site, api, student_a, manager, requests):
    row = ModuleSettings.objects.get()
    row.ai = replace(ai_service.current(), url="https://gateway.invalid/v1").encrypted()
    row.save()
    assert save_quota(api(manager), student_a, BUDGET).data["synced"]
    student = api(student_a)
    key = issue(student).data["key"]
    assert send(student) == 200
    auth = route(api, key, internal=True)
    assert auth["X-Phase-Authorization"] == "Bearer " + key
    result = api().post(BASE + "relay/", {"model": MODEL}, format="json", secure=True,
                        HTTP_AUTHORIZATION="Bearer " + key)
    assert result.status_code == 200 and b"completed" in b"".join(result.streaming_content)
    assert len(requests) == 2 and requests[0] == requests[1] and key != requests[0]


def test_gateway_model_changes_do_not_rotate_or_overwrite_keys(site, api, manager, ops, student_a,
                                                              gateway, requests, monkeypatch):
    admin, student = api(manager), api(student_a)
    assert save_quota(admin, student_a, BUDGET).data["synced"]
    gateway[0]["models"] = ["test/restricted"]
    key = issue(student).data["key"]
    assert gateway[0]["models"] == ["test/restricted"]
    old = CodexGrant.objects.get()
    catalog(monkeypatch, "test/new")
    saved = api(ops).put(SERVICE, {**site, "sync_catalog": True, "revision": 1}, format="json", secure=True)
    assert saved.status_code == 200
    assert send(student, "test/new") == 200
    assert route(api, key, internal=True).status_code == 204
    assert CodexGrant.objects.get().sealed_key == old.sealed_key
    assert save_quota(admin, student_a, {**BUDGET, "amount": 12}).data["synced"]
    assert gateway[0]["models"] == ["test/restricted"]


def test_cannot_reuse_another_members_gateway_key(site, api, manager, student_a, gateway, requests):
    admin = api(manager)
    for user in (manager, student_a):
        assert save_quota(admin, user, BUDGET).data["synced"]
        assert send(api(user)) == 200
    assert requests[0] != requests[1]
    stolen = CodexGrant.objects.get(member=manager).sealed_key
    CodexGrant.objects.filter(member=student_a).update(sealed_key=stolen)
    assert send(api(student_a)) == 503 and issue(api(student_a)).status_code == 503
    assert len(requests) == 2


def test_legacy_web_grant_never_overrides_a_paused_budget(site, api, group, manager, student_a, gateway):
    student = api(student_a)
    Access.objects.create(group=group, member=student_a, changed_by=manager, enabled=True, monthly_requests=12)
    assert save_quota(api(manager), student_a, None).data["synced"]
    assert not student.get("/api/ai/overview/").data["enabled"]
    assert send(student) == 403 and issue(student).status_code == 403
    assert not gateway


def restore_grants():
    sql = (Path(__file__).resolve().parents[3] / "scripts/restore.sh").read_text(encoding="utf8")
    with connection.cursor() as cursor:
        cursor.execute(sql.split("<<'CODEX_SQL'\n", 1)[1].split("\nCODEX_SQL", 1)[0])


def test_restore_holds_both_channels_and_keeps_identity(site, api, manager, student_a, gateway, requests):
    student, admin = api(student_a), api(manager)
    assert save_quota(admin, student_a, BUDGET).data["synced"]
    key = issue(student).data["key"]
    assert send(student) == 200
    original = CodexGrant.objects.get()
    restore_grants()
    held = CodexGrant.objects.get()
    assert held.caller == original.caller and held.sealed_key == "" and held.sync_pending and held.pending_amount == 0
    assert route(api, key, internal=True).status_code == 401 and send(student) == 403
    assert save_quota(admin, student_a, BUDGET).status_code == 409
    call_command("hold_codex", confirm=True)
    assert send(student) == 403
    assert save_quota(admin, student_a, BUDGET).data["synced"]
    assert send(student) == 200 and requests[0] != requests[1]
    assert len(gateway) == 1 and CodexGrant.objects.get().caller == original.caller
    assert route(api, key, internal=True).status_code == 401


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("shared", [False, True])
def test_rollback_leaves_a_readable_gateway_without_reusing_the_probe_key(group, shared):
    model_group = str(group.pk)
    due = timezone.now() + timezone.timedelta(minutes=5)
    # Historical migration fixture, independent of the current settings format.
    saved = dict(url=ai_service.LOCAL, models=[MODEL], web_groups=[model_group], search=False, pool="",
                 codex_models=[MODEL], codex_groups=[model_group], handoff_groups=[model_group],
                 web_key=secrets.token_hex(), admin_key=secrets.token_hex(), monitor_model=MODEL, interval=15)
    if shared:
        saved.update(unified=True, group_models={model_group: [MODEL]})
    row = ModuleSettings.objects.create(pk=1, ai=saved, next_probe_at=due)
    executor = MigrationExecutor(connection)
    current = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate([("codex_access", "0004_handoff")])
        row.refresh_from_db()
        assert set(row.ai) == {
            "url", "models", "web_groups", "web_key", "search", "codex_models", "codex_groups",
            "admin_key", "handoff_groups", "pool", "monitor_model", "interval",
        }
        if shared:
            assert not any(row.ai[k] for k in ("web_key", "web_groups", "codex_groups", "handoff_groups", "interval"))
            assert row.ai["admin_key"] == saved["admin_key"] and row.next_probe_at is None
        else:
            assert row.ai == saved and row.next_probe_at == due
    finally:
        MigrationExecutor(connection).migrate(current)
