import json
import secrets
import uuid
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from accounts.models import User
from codex_access import magpie
from codex_access.models import CodexGrant
from codex_access.tests.test_access import gateway, issue, save_quota
from codex_access.tests.test_shared import BUDGET, MODEL, MODELS, SERVICE, site
from core import audit
from core.models import AdminEvent, ModuleSettings

from .test_system import MAIL

URL = "/api/system/events/"


def test_budget_batch_across_outcomes_and_roles(api, site, manager, advisor, student_a, student_b, other_manager,
                                                ops, monkeypatch):
    for user in (None, student_a, manager, advisor, other_manager):
        assert api(user).get(URL).status_code == 403
    assert api(ops).post(URL, {}, format="json").status_code == 405
    actor, viewer = api(advisor), api(ops)
    assert save_quota(actor, other_manager, BUDGET, unified=True).status_code == 404
    assert not AdminEvent.objects.filter(action="budget").exists()
    assert save_quota(actor, student_a, BUDGET, unified=True).status_code == 200
    batch = {"unified": True, "batch": str(uuid.uuid4())}
    updated = {"amount": 12.34, "period": "month"}
    assert save_quota(actor, student_a, updated, **batch).data["synced"]
    assert save_quota(actor, student_b, updated, revision="stale", **batch).status_code == 409
    with monkeypatch.context() as patch:
        patch.setattr(magpie, "write_limit", lambda *args: False)
        assert not save_quota(actor, manager, BUDGET, **batch).data["synced"]
        patch.setattr(magpie, "stage_limit", lambda *args: (_ for _ in ()).throw(magpie.Unavailable("hidden")))
        assert save_quota(actor, advisor, updated, **batch).status_code == 503
    assert not CodexGrant.objects.filter(member__in=[advisor, student_b]).exists()
    filtered = viewer.get(URL, {"action": "budget", "actor": advisor.name, "target": "#" + str(student_b.pk),
                                "group": advisor.group_id, "outcome": "conflict"})
    assert "no-store" in filtered["Cache-Control"] and filtered.data["count"] == 1
    group = filtered.data["results"][0]
    assert group["totals"] == {"applied": 1, "failed": 1, "pending": 1, "conflict": 1}
    assert group["batch_label"] == "批量设置额度"  # mixed enable and adjust
    assert group["actor_id"] == advisor.pk and group["group"] == advisor.group.name
    assert group["batch"] != batch["batch"]
    items = viewer.get(URL, {"batch": group["batch"]})
    assert items.data["count"] == 4 and b"hidden" not in items.content
    by_person = {e["target_id"]: e for e in items.data["results"]}
    assert by_person[student_b.pk]["changes"] == []
    assert by_person[student_a.pk]["changes"] == [
        {"field": "上限", "old": "$8.00", "new": "$12.34"},
        {"field": "周期", "old": "每周", "new": "每月"},
    ]
    assert save_quota(api(manager), student_a, None, **batch).data["synced"]
    assert AdminEvent.objects.first().batch != group["batch"]
    assert viewer.get(URL).data["results"][0]["batch_label"] == "批量停用 AI"
    assert viewer.get(URL, {"action": "budget"}).data["count"] == 3
    assert viewer.get(URL, {"group": other_manager.group_id}).data["count"] == 0
    assert save_quota(actor, student_a, BUDGET, batch="bad", unified=True).status_code == 400


def test_batch_label_uses_the_whole_batch_when_filtered_by_conflict(api, site, advisor, student_a, student_b, ops):
    actor, viewer = api(advisor), api(ops)
    batch = {"unified": True, "batch": str(uuid.uuid4())}
    assert save_quota(actor, student_a, BUDGET, **batch).data["synced"]
    assert save_quota(actor, student_b, BUDGET, revision="stale", **batch).status_code == 409
    row = viewer.get(URL, {"outcome": "conflict"}).data["results"][0]
    assert row["batch_label"] == "批量启用 AI" and row["totals"] == {"applied": 1, "conflict": 1}
    batch["batch"] = str(uuid.uuid4())
    assert save_quota(actor, student_a, {"amount": 12, "period": "month"}, **batch).data["synced"]
    assert viewer.get(URL).data["results"][0]["batch_label"] == "批量调整额度"


def test_site_group_model_and_credential_changes_are_safe(api, ops, manager, student_a, site):
    viewer = api(ops)
    extra = "test/lite"
    body = {**site, "revision": 1, "models": [MODEL, extra], "web_key": secrets.token_hex()}
    assert viewer.put(SERVICE, body, format="json", secure=True).status_code == 200
    selection = {"selected": [MODEL], "revision": 2}
    assert api(manager).put(MODELS, selection, format="json", secure=True).status_code == 200
    model = AdminEvent.objects.get(action="models")
    assert model.actor_id == manager.pk and model.group_id == manager.group_id
    assert model.changes[-1]["new"] == MODEL
    assert save_quota(api(manager), student_a, BUDGET, unified=True).data["synced"]
    key = issue(api(student_a)).data["key"]
    assert viewer.put("/api/system/modules/", {"revision": 3, "enabled": ["reports", "ai"]}, format="json").status_code == 200
    assert "周报" in AdminEvent.objects.get(action="modules").changes[0]["new"]
    assert viewer.put("/api/system/mail/", MAIL, format="json").status_code == 200
    response = viewer.get(URL)
    raw = response.content.decode()
    assert "调用凭证" in raw and "授权码" in raw
    assert response.data["count"] == 6
    for value in (key, body["url"], body["admin_key"], body["web_key"], body["pool"],
                  MAIL["mail_host"], MAIL["mail_username"], MAIL["mail_password"]):
        assert value and value not in raw
        assert not any(value in json.dumps(changes) for changes in AdminEvent.objects.values_list("changes", flat=True))


def test_account_roles_reset_and_application_audit(api, ops, manager, advisor, student_a, student_b):
    viewer, admin, approver = api(ops), api(manager), api(advisor)
    student_a.name = "历史姓名"
    student_a.save()
    path = f"/api/members/{student_a.pk}/"
    assert approver.post(path + "manager/", {"is_manager": True}, format="json").status_code == 200
    assert approver.post(path + "manager/", {"is_manager": True}, format="json").status_code == 200
    assert AdminEvent.objects.get(action="account").changes == [{"field": "管理员", "old": "关闭", "new": "开启"}]
    assert admin.patch(path, {"is_active": False}, format="json").status_code == 404
    assert viewer.patch(f"/api/system/accounts/{student_a.pk}/", {"role": "advisor", "is_approver": True},
                        format="json").status_code == 200
    assert {c["field"] for c in AdminEvent.objects.first().changes} == {"基础角色", "终审人"}
    assert admin.patch(f"/api/members/{student_b.pk}/", {"member_status": "graduated"}, format="json").status_code == 200
    assert AdminEvent.objects.first().changes[0]["new"] == "已毕业"
    password = secrets.token_hex()
    assert viewer.post(f"/api/system/accounts/{student_a.pk}/reset-password/", {"password": password}, format="json").status_code == 204
    User.objects.filter(pk=student_a.pk).update(name="新姓名")
    assert viewer.get(URL, {"target": "历史姓名"}).data["count"] == 3
    assert viewer.get(URL, {"target": "新姓名"}).data["count"] == 0
    url = "/api/members/"
    invite = admin.post(url + "signup/", {"open": True}, format="json").data["code"]
    submitted = User.objects.create_user("applicant", name="应删除", group=manager.group, pending=True, is_active=False)
    assert admin.post(url + "reject/", {"ids": [submitted.pk]}, format="json").data["count"] == 1
    assert not User.objects.filter(pk=submitted.pk).exists()
    raw = viewer.get(URL).content.decode()
    assert all(v not in raw for v in [password, invite, "应删除", "applicant"])


def test_retention_filters_and_page_bounds(api, ops, group):
    viewer = api(ops)
    now = timezone.now()
    first = audit.record(ops, "modules")
    AdminEvent.objects.filter(pk=first.pk).update(at=now - timedelta(days=731))
    for _ in range(20):
        audit.record(ops, "group", group=group)
    batch = str(uuid.uuid4())
    for _ in range(23):
        event = audit.record(ops, "approve", group=group, batch=batch)
    current = timezone.localdate().isoformat()
    assert viewer.get(URL, {"from": current, "to": current}).data["count"] == 21
    assert len(viewer.get(URL, {"page": 2}).data["results"]) == 1
    assert len(viewer.get(URL, {"page": 2, "batch": event.batch}).data["results"]) == 3
    for params in ({"from": "bad"}, {"to": "2026-02-30"}, {"actor": "\x00"}, {"group": "-1"},
                   {"action": "invalid"}, {"outcome": "unknown"}, {"batch": "raw"}, {"from": current, "to": "2000-01-01"}):
        assert viewer.get(URL, params).status_code == 400
    output = StringIO()
    call_command("purge_admin_events", "--dry-run", stdout=output)
    assert AdminEvent.objects.count() == 44 and "events: 1" in output.getvalue()
    call_command("purge_admin_events", stdout=output)
    call_command("purge_admin_events", stdout=output)
    assert AdminEvent.objects.count() == 43


def test_legacy_web_and_finance_changes_use_selected_fields_only(api, settings, student_a, manager, ops):
    settings.PHASE_AI_MODE = "full"
    settings.PHASE_AI_BASE_URL = "https://provider.invalid/v1"
    settings.PHASE_AI_API_KEY = secrets.token_hex()
    settings.PHASE_AI_MODELS = ["test-model"]
    admin = api(manager)
    rule = {"enabled": True, "monthly_requests": 40}
    path = f"/api/ai/members/{student_a.pk}/"
    assert admin.patch(path, rule, format="json").status_code == 200
    assert admin.patch(path, rule, format="json").status_code == 200
    event = AdminEvent.objects.get(action="web")
    assert event.target_id == student_a.pk and event.changes[-1]["new"] == 40
    address = secrets.token_hex(4) + "@example.invalid"
    assert admin.patch("/api/reimbursements/finance-email/", {"finance_email": address}, format="json").status_code == 200
    viewer = api(ops)
    group = f"/api/system/groups/{manager.group_id}/"
    assert viewer.patch(group, {"name": "新组名"}, format="json").status_code == 200
    log = viewer.get(URL).content.decode()
    assert address not in log and settings.PHASE_AI_API_KEY not in log
    assert "财务邮箱" in log and "新组名" in log and event.group in log


def test_module_write_and_event_commit_together(api, ops, monkeypatch):
    from django.db import IntegrityError

    settings = ModuleSettings.objects.create(pk=1)
    record = audit.record

    def fail(*args, **kwargs):
        record(*args, **kwargs)
        raise IntegrityError()

    monkeypatch.setattr(audit, "record", fail)
    with pytest.raises(IntegrityError):
        api(ops).put("/api/system/modules/", {"revision": 0, "enabled": ["ai"]}, format="json")
    settings.refresh_from_db()
    assert settings.enabled is None and not AdminEvent.objects.exists()


def test_switching_to_one_budget_keeps_local_access_in_the_log():
    from dataclasses import replace

    from core.ai_service import LOCAL, Service
    from system.ai import site_policy

    legacy = Service(url=LOCAL, models=["p/m"], web_groups=["1"], search=False, codex_models=["p/m"],
                     codex_groups=["1"], handoff_groups=[], pool="", web_key="w", admin_key="a")
    before, after = site_policy(legacy), site_policy(replace(legacy, unified=True))
    assert {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)} == {"统一额度"}
