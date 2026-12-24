"""Base role and the two tags, member details, the roster (issue #48 R1, S1)."""

import importlib
import io

import pytest
from django.apps import apps
from openpyxl import load_workbook

from accounts.models import User
from conftest import make_user
from reports.queries import current_week_start, missing_students

pytestmark = pytest.mark.django_db


def test_old_roles_become_a_base_role_and_tags(group):
    migration = importlib.import_module("accounts.migrations.0006_roles_and_identity")
    old_manager, old_advisor = make_user("old_mgr", group), make_user("old_adv", group, User.Role.ADVISOR)
    User.objects.filter(pk=old_manager.pk).update(role="manager")  # as stored before the change
    migration.split_roles(apps, None)
    old_manager.refresh_from_db()
    old_advisor.refresh_from_db()
    assert (old_manager.role, old_manager.is_manager, old_manager.is_approver) == ("student", True, False)
    assert (old_advisor.role, old_advisor.is_manager, old_advisor.is_approver) == ("advisor", False, True)
    migration.join_roles(apps, None)
    assert User.objects.get(pk=old_manager.pk).role == "manager"


def test_the_approver_gives_and_takes_back_the_manager_tag(api, group, student_a, manager, advisor, ops):
    url = f"/api/members/{student_a.id}/manager/"
    for outsider in (student_a, manager):  # a manager cannot make more managers
        assert api(outsider).post(url, {"is_manager": True}, format="json").status_code == 403
    r = api(advisor).post(url, {"is_manager": True}, format="json")
    assert r.status_code == 200 and r.data["is_manager"] is True
    student_a.refresh_from_db()
    assert student_a.is_manager and not student_a.is_approver and student_a.role == "student"
    assert api(advisor).post(url, {"is_manager": False}, format="json").data["is_manager"] is False
    ops.group = group  # a superuser in the group: never through the members page
    ops.save()
    assert api(advisor).post(f"/api/members/{ops.id}/manager/", {"is_manager": True}, format="json").status_code == 404


def test_a_student_manager_runs_affairs_without_other_students_records(api, manager, student_b):
    client = api(manager)
    assert client.get("/api/members/?status=active").status_code == 200
    assert client.post("/api/equipment/", {"code": "UT-1", "name": "探伤仪", "status": "available"}, format="json").status_code == 201
    assert client.get("/api/reports/missing/").status_code == 403


def test_the_identity_goes_with_the_base_role(api, group, student_a, manager, ops):
    """教师 is an advisor's identity and the three kinds of student a student's; 博士后 and 科研助理 go with either."""
    members, system = api(manager), api(ops)
    new = {"username": "2026009", "name": "新成员", "password": "Init-2026-pass!"}

    def refused(response, text):
        return response.status_code == 400 and response.data["errors"] == {"identity": [text]}

    # the members page: a manager's students
    assert refused(members.patch(f"/api/members/{student_a.id}/", {"identity": "teacher"}, format="json"), "基础角色是学生，身份不能是教师")
    assert refused(members.post("/api/members/", {**new, "identity": "teacher"}, format="json"), "基础角色是学生，身份不能是教师")
    assert members.post("/api/members/", {**new, "identity": "postdoc"}, format="json").status_code == 201
    # 系统管理: either base role
    account = {**new, "username": "t_new", "group_id": group.id, "role": "advisor"}
    assert refused(system.post("/api/system/accounts/", {**account, "identity": "phd"}, format="json"), "基础角色是导师，身份不能是博士生")
    assert system.post("/api/system/accounts/", {**account, "identity": "teacher"}, format="json").status_code == 201
    # a new base role: the identity has to change with it
    assert members.patch(f"/api/members/{student_a.id}/", {"identity": "master"}, format="json").status_code == 200
    url = f"/api/system/accounts/{student_a.id}/"
    assert refused(system.patch(url, {"role": "advisor"}, format="json"), "基础角色是导师，身份不能是硕士生")
    assert system.patch(url, {"role": "advisor", "identity": "assistant"}, format="json").status_code == 200
    # a pair saved before this rule stays until either field is written
    User.objects.filter(pk=student_a.pk).update(role="student", identity="teacher")
    assert system.patch(url, {"name": "改名"}, format="json").status_code == 200
    assert refused(system.patch(url, {"identity": "teacher"}, format="json"), "基础角色是学生，身份不能是教师")


def test_other_has_a_students_rights_no_identity_and_no_weekly_report(api, group, student_a, student_b, manager, advisor, ops):
    User.objects.filter(pk=student_a.pk).update(identity="master")
    url = f"/api/system/accounts/{student_a.id}/"
    refused = api(ops).patch(url, {"role": "other"}, format="json")
    assert refused.status_code == 400 and refused.data["errors"] == {"identity": ["基础角色是其他，身份不能是硕士生"]}
    assert api(ops).patch(url, {"role": "other", "identity": ""}, format="json").status_code == 200
    student_a.refresh_from_db()
    missing = missing_students(advisor, current_week_start())
    assert student_b in missing and student_a not in missing
    # the person: nothing of an advisor's or manager's, and no identity of their own choosing
    me = api(student_a)
    assert me.patch("/api/auth/me/", {"identity": "postdoc"}, format="json").status_code == 400
    assert me.get("/api/auth/me/").data["is_supervisor"] is False
    assert me.get("/api/members/export/").status_code == 403
    assert "username" not in me.get("/api/members/", {"search": student_b.name}).data["results"][0]
    # the group's manager still looks after the account, but not its role
    members, member = api(manager), f"/api/members/{student_a.id}/"
    assert members.patch(member, {"research_direction": "超声", "role": "advisor"}, format="json").data["role"] == "other"
    assert members.patch(member, {"identity": "assistant"}, format="json").status_code == 400
    assert members.patch(f"/api/members/{advisor.id}/", {"research_direction": "超声"}, format="json").status_code == 404
    assert [m["id"] for m in members.get("/api/members/", {"role": "other"}).data["results"]] == [student_a.id]


def test_member_details_status_filters_and_roster(api, group, student_a, student_b, manager, advisor):
    client = api(manager)
    r = client.patch(f"/api/members/{student_b.id}/", {
        "identity": "master", "enrollment_year": 2022, "member_status": "graduated", "tags": [" 安全员 ", "安全员", ""],
    }, format="json")
    assert r.status_code == 200, r.data
    assert (r.data["identity"], r.data["enrollment_year"], r.data["member_status"], r.data["tags"]) == ("master", 2022, "graduated", ["安全员"])
    student_b.refresh_from_db()
    assert not student_b.is_active and student_b.graduated  # graduated: does not sign in
    client.patch(f"/api/members/{student_a.id}/", {"identity": "phd", "enrollment_year": 2024, "tags": ["博导"]}, format="json")

    def names(query):
        return {row["name"] for row in client.get(f"/api/members/?{query}").data["results"]}

    assert names("status=graduated") == {"s_b"}
    assert names("status=active") == {"s_a", "mgr", "adv"}
    assert names("status=disabled") == set()
    assert names("identity=phd") == {"s_a"} and names("year=2024") == {"s_a"} and names("tag=博导") == {"s_a"}
    assert names("flag=approver") == {"adv"}
    for odd in ("identity=nope", "year=²", "status=nope", "flag=nope", "tag=%00"):
        assert names(odd) == set()
    assert client.patch(f"/api/members/{student_a.id}/", {"enrollment_year": 1800}, format="json").status_code == 400
    assert client.patch(f"/api/members/{manager.id}/", {"member_status": "disabled"}, format="json").status_code == 400  # self

    # back in the group: 在籍 again, no longer marked graduated
    assert client.patch(f"/api/members/{student_b.id}/", {"member_status": "active"}, format="json").data["member_status"] == "active"
    student_b.refresh_from_db()
    assert student_b.is_active and not student_b.graduated

    roster = client.get("/api/members/export/", {"identity": "phd"})
    assert roster.status_code == 200 and roster["Content-Disposition"].startswith("attachment")
    rows = list(load_workbook(io.BytesIO(roster.content))["花名册"].iter_rows(values_only=True))
    assert rows[0][:3] == ("姓名", "学号 / 工号", "基础角色") and [r[0] for r in rows[1:]] == ["s_a"]
    assert rows[1][5:9] == ("博士生", "2024级", "在籍", "博导")
    assert api(student_a).get("/api/members/export/").status_code == 403  # login names and contact details
