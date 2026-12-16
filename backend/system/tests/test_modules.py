import secrets
from datetime import date

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.models import ModuleSettings, Notification
from core.modules import MODULES
from equipment.models import Equipment
from knowledge.models import Doc
from procurement.models import PurchaseRequest
from reports.models import WeeklyReport
from research.models import Experiment
from specimens.models import Specimen
from workbench.reminders import build_digests


URL = "/api/system/modules/"


def save(client, keys, revision=0):
    return client.put(URL, {"enabled": keys, "revision": revision}, format="json")


def test_only_ops_can_change_modules_and_an_old_form_cannot_overwrite(api, ops, advisor, manager, student_a, settings):
    settings.PHASE_AI_MODE = "off"
    settings.PHASE_AI_API_KEY = secrets.token_hex()
    for member in (None, advisor, manager, student_a):
        assert api(member).get(URL).status_code == save(api(member), ["ai"]).status_code == 403
    site = api(ops)
    first = site.get(URL)
    assert first["Cache-Control"] == "no-store" and first.data["enabled"] is None
    assert "ai" not in first.data["defaults"] and "reports" in first.data["defaults"]
    assert settings.PHASE_AI_API_KEY not in first.content.decode()
    for invalid in (["unknown"], ["ai", "ai"], ["handoff"], ["system"], "reports", [None]):
        assert save(site, invalid).status_code == 400
    assert not ModuleSettings.objects.exists()
    saved = save(site, ["reports", "ai"])
    assert saved.data["enabled"] == ["ai", "reports"] and saved.data["revision"] == 1
    assert save(api(ops), []).status_code == 409
    assert site.get(URL).data == saved.data
    assert ModuleSettings.objects.get().changed_by == ops
    assert save(site, [], 1).status_code == 200
    assert api(student_a).get("/api/auth/me/").data["modules"] == []
    assert site.get("/api/system/mail/").status_code == 200
    assert save(site, None, 2).status_code == 200
    assert api(student_a).get("/api/projects/").status_code == 200
    assert api(student_a).get("/api/ai/overview/").status_code == 404


def test_configuration_hint_uses_the_gateway_rules_without_exposing_credentials(api, ops, settings):
    settings.PHASE_CODEX_GATEWAY = "https://gateway.invalid"
    settings.PHASE_CODEX_GROUPS = settings.PHASE_CODEX_HANDOFF_GROUPS = ["1"]
    settings.PHASE_CODEX_POOL = ""
    settings.PHASE_CODEX_ADMIN_KEY = secrets.token_hex()
    site = api(ops)
    for model, ready in (("invalid", False), ("example/model", True)):
        settings.PHASE_CODEX_MODELS = [model]
        response = site.get(URL)
        states = {m["key"]: m["configured"] for m in response.data["modules"]}
        assert states["codex"] is states["handoff"] is ready
        assert settings.PHASE_CODEX_ADMIN_KEY not in response.content.decode()
        assert settings.PHASE_CODEX_GATEWAY not in response.content.decode()


def test_group_and_personal_permissions_remain_in_force(api, ops, student_a, other_advisor, settings):
    settings.PHASE_AI_MODE = "ai-reports"
    settings.PHASE_AI_GROUPS = [str(student_a.group_id)]
    settings.PHASE_CODEX_GROUPS = []
    student, other = api(student_a), api(other_advisor)
    inherited = student.get("/api/auth/me/").data
    assert inherited["ai_mode"] == "ai-reports" and "research" in inherited["modules"]
    assert student.get("/api/experiments/").status_code == 200
    assert other.get("/api/projects/").status_code == 200  # out of the deployment pilot
    assert save(api(ops), ["ai", "codex", "handoff", "reports"]).status_code == 200
    assert student.get("/api/experiments/").status_code == 403
    assert student.get("/api/ai/overview/").data["enabled"] is False
    assert student.get("/api/ai/usage/").status_code == 403
    assert student.get("/api/codex/overview/", secure=True).status_code == 404
    assert other.get("/api/auth/me/").data["modules"] == ["reports"]
    assert other.get("/api/ai/overview/").status_code == 404
    assert other.get("/api/projects/").status_code == 403
    assert student.patch("/api/auth/me/", {"modules": ["projects"], "codex_enabled": True}, format="json").data["modules"] == ["ai", "reports"]


def test_one_module_at_a_time_and_no_backdoor_via_post_or_download(api, ops, manager):
    site, member = api(ops), api(manager)
    endpoints = {
        "projects": "projects", "reports": "reports", "research": "experiments", "achievements": "achievements",
        "equipment": "equipment", "inventory": "consumables", "notifications": "notifications", "members": "members",
        "workbench": "dashboard", "specimens": "specimens", "meetings": "meetings", "procurement": "purchases",
        "knowledge": "docs",
    }
    assert set(endpoints) | {"ai", "codex", "handoff"} == MODULES.keys()
    for version, (key, name) in enumerate(endpoints.items()):
        assert save(site, [key], version).status_code == 200
        assert member.get(f"/api/{name}/").status_code == 200, key
    assert save(site, [], len(endpoints)).status_code == 200
    for name in [*endpoints.values(), "runs", "datasets", "storage-usage", "bookings", "reimbursements",
                 "files/1/download", "project-files/1/file", "report-files/1/file"]:
        disabled = member.get(f"/api/{name}/")
        assert disabled.status_code == 403 and disabled.data["code"] == "module_disabled", name
    assert member.post("/api/projects/", {}, format="json").status_code == 403
    for resource in ("tasks", "milestones"):
        assert member.patch(f"/api/{resource}/1/", {}, format="json").status_code == 403
    assert member.post("/api/reports/1/files/", {"file": SimpleUploadedFile("data.txt", b"abc")}).status_code == 403
    assert member.get("/api/auth/me/").status_code == 200


def test_reports_remain_editable_without_research_or_directory(api, ops, student_a, advisor, other_advisor, project):
    record = Experiment.objects.create(owner=student_a, project=project, title="已引用的实验", date="2026-12-14")
    report = WeeklyReport.objects.create(owner=student_a, week_start="2026-12-14")
    report.experiments.add(record)
    url = f"/api/reports/{report.pk}/"
    client = api(student_a)
    site = api(ops)
    assert save(site, ["reports"]).status_code == 200
    assert client.get("/api/reports/week-records/").status_code == 403
    assert client.get("/api/auth/member-options/").status_code == 403
    assert api(advisor).get("/api/members/").status_code == 403
    options = api(advisor).get("/api/auth/member-options/").data["results"]
    assert all(set(row) == {"id", "name"} and row["id"] != other_advisor.id for row in options)
    assert any(row["id"] == student_a.id for row in options)
    assert client.patch(url, {"experiment_ids": []}, format="json").status_code == 403
    assert client.patch(url, {"done": "完成试验"}, format="json").status_code == 200
    assert client.post(url + "submit/").status_code == 200
    assert client.get(f"/api/experiments/{record.pk}/").status_code == 403
    assert save(site, ["research", "reports"], 1).status_code == 200
    assert client.get(f"/api/experiments/{record.pk}/").status_code == 200
    assert client.get(url).data["experiments"][0]["id"] == record.pk
    assert client.get(url).data["done"] == "完成试验"


def test_member_options_do_not_expose_an_unnamed_teammates_login(api, ops, student_a, advisor):
    advisor.name = ""
    advisor.save(update_fields=["name"])
    assert save(api(ops), ["projects"]).status_code == 200
    rows = api(student_a).get("/api/auth/member-options/").data["results"]
    assert {"id": advisor.id, "name": f"成员 {advisor.id}"} in rows


def test_pausing_members_keeps_the_invitation_but_blocks_signup_and_email(api, ops, student_a):
    group = student_a.group
    group.signup_code = secrets.token_urlsafe(9)
    group.save()
    client = api()
    site = api(ops)
    assert save(site, ["reports"]).status_code == 200
    url = "/api/auth/register/"
    assert client.get(url).data == {"verify_email": False, "open": False}
    for path in (url, url + "email-code/"):
        response = client.post(path, {"code": group.signup_code}, format="json")
        assert response.status_code == 403 and response.data["code"] == "module_disabled"
        assert "自助注册已暂停" in response.data["message"]
    assert save(site, ["members"], 1).status_code == 200
    assert client.get(url).data.get("open", True)
    assert "code" not in client.post(url, {"code": group.signup_code}, format="json").data["errors"]


def test_dataset_creation_respects_the_projects_switch(api, ops, student_a, project):
    site, member = api(ops), api(student_a)
    assert save(site, ["research"]).status_code == 200
    url = "/api/datasets/"
    data = {"name": "原始波形", "project_id": project.pk}
    blocked = member.post(url, data, format="json")
    assert blocked.status_code == 403 and blocked.data["code"] == "module_disabled"
    assert member.get(url).data["count"] == 0
    assert member.post(url, {**data, "project_id": None}, format="json").status_code == 201
    assert save(site, ["research", "projects"], 1).status_code == 200
    assert member.post(url, data, format="json").data["project"]["id"] == project.id


def test_cannot_add_or_clear_links_to_closed_modules(api, ops, student_a, project):
    group = student_a.group
    device = Equipment.objects.create(group=group, code="E", name="仪器")
    sample = Specimen.objects.create(group=group, code="S", name="试件")
    record = Experiment.objects.create(owner=student_a, project=project, equipment_item=device, title="原记录", date="2026-12-14")
    record.specimen_items.add(sample)
    doc = Doc.objects.create(group=group, author=student_a, category="manual", title="说明", equipment=device)
    client = api(student_a)
    assert save(api(ops), ["research", "knowledge"]).status_code == 200
    url = f"/api/experiments/{record.pk}/"
    for link in ({"project_id": project.id}, {"equipment_item_id": 1}, {"specimen_item_ids": [1]},
                 {"project_id": None}, {"equipment_item_id": None}, {"specimen_item_ids": []}):
        response = client.patch(url, link, format="json")
        assert response.status_code == 403
        assert response.data["code"] == "module_disabled"
    assert client.patch(url, {"title": "修改正文"}, format="json").status_code == 200
    record.refresh_from_db()
    assert record.project == project and record.equipment_item == device and list(record.specimen_items.all()) == [sample]
    url = f"/api/docs/{doc.pk}/"
    assert client.patch(url, {"equipment_id": None}, format="json").status_code == 403
    assert client.patch(url, {"title": "修改说明"}, format="json").status_code == 200
    doc.refresh_from_db()
    assert doc.equipment == device


def test_equipment_preserves_purchase_while_procurement_is_closed(api, ops, manager):
    purchase = PurchaseRequest.objects.create(owner=manager, status=PurchaseRequest.Status.ARRIVED)
    device = Equipment.objects.create(group=manager.group, name="仪器", code="E", purchase=purchase)
    client = api(manager)
    site = api(ops)
    url = f"/api/equipment/{device.pk}/"
    assert save(site, ["equipment"]).status_code == 200
    for value in (None, purchase.pk):
        assert client.patch(url, {"purchase_id": value}, format="json").status_code == 403
    assert client.patch(url, {"location": "新位置"}, format="json").data["purchase"]["id"] == purchase.id
    assert save(site, ["equipment", "procurement"], 1).status_code == 200
    assert client.patch(url, {"purchase_id": None}, format="json").data["purchase"] is None


def test_aggregate_views_and_reminders_filter_closed_features(api, ops, student_a, project):
    student_a.email = "member@example.invalid"
    student_a.save(update_fields=["email"])
    Experiment.objects.create(owner=student_a, project=project, title="复核实验", date="2026-12-14")
    item = Notification.objects.create(group=student_a.group, recipient=student_a, title="复核", link="/experiments/1")
    site, user = api(ops), api(student_a)
    keys = ["workbench", "notifications"]
    assert save(site, keys).status_code == 200
    assert user.get("/api/dashboard/").data["my"]["draft_experiments_count"] == 0
    assert user.get("/api/search/?q=复核").data == []
    assert user.get("/api/suggestions/equipment.location/").status_code == 404
    assert user.get("/api/notifications/unread-count/").data == {"count": 0}
    assert user.post("/api/notifications/read-all/").data["updated"] == 0
    assert not list(build_digests(date(2026, 12, 18), "https://example.invalid"))
    assert save(site, keys + ["research"], 1).status_code == 200
    assert user.get("/api/dashboard/").data["my"]["draft_experiments_count"] == 1
    assert user.get("/api/search/?q=复核").data[0]["module"] == "experiments"
    assert user.get("/api/notifications/").data["results"][0]["id"] == item.pk
    assert save(site, ["reports"], 2).status_code == 200
    assert len(list(build_digests(date(2026, 12, 18), "https://example.invalid"))) == 1
