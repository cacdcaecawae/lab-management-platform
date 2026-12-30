"""Every tool once against the real views, with data in each list: a renamed or missing field fails here."""
import json
import uuid
from datetime import datetime, time, timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone

from accounts.models import User, this_monday
from agent_access import registry
from assistant.models import Access, Conversation, Turn, Usage
from codex_access.tests.test_access import gateway  # noqa: F401
from codex_access.tests.test_activity import TODAY, book, enable  # noqa: F401
from codex_access.tests.site import update_ai
from codex_access.models import Handoff
from codex_access.tests.test_shared import site  # noqa: F401
from codex_access.tests.test_usage import ledger  # noqa: F401
from core import modules
from core.models import ModuleSettings, Notification
from equipment.models import Booking
from meetings.models import ActionItem

from .test_agent import connect, names, use, week  # noqa: F401

pytestmark = pytest.mark.django_db
SECRET = "机密"


def open_all():
    row, _ = ModuleSettings.objects.get_or_create(pk=1)
    row.enabled = sorted(modules.MODULES)
    row.save()
    if row.ai:
        update_ai(handoff_groups=row.ai["groups"])


@pytest.fixture(autouse=True)
def opened(db):
    open_all()
    cache.clear()


def created(response):
    assert response.status_code in (200, 201), response.content.decode()
    return response.json()


@pytest.fixture
def lab(api, student_a, student_b, manager, advisor, project):
    """Rows in every module, made through the site's own endpoints."""
    boss, member = api(manager), api(student_a)
    tomorrow = datetime.combine(timezone.localdate() + timedelta(days=1), time(9), timezone.get_current_timezone())
    made = {"project": project.pk, "tomorrow": tomorrow}
    made["task"] = created(member.post(f"/api/projects/{project.pk}/tasks/", {
        "title": "标定探头", "description": "说明" * 1000, "assignee_id": student_a.pk, "due_date": str(tomorrow.date())}, format="json"))["id"]
    stone = created(member.post(f"/api/projects/{project.pk}/milestones/", {"title": "中期", "due_date": str(tomorrow.date())}, format="json"))
    created(member.patch(f"/api/milestones/{stone['id']}/", {"done": True}, format="json"))
    created(member.post(f"/api/projects/{project.pk}/logs/", {"date": str(timezone.localdate()), "content": "完成标定"}, format="json"))
    meeting = created(boss.post("/api/meetings/", {
        "date": str(timezone.localdate()), "title": "周例会", "minutes": "讨论标定",
        "agenda": [{"presenter_id": student_a.pk, "topic": "标定进展"}],
        "actions": [{"owner_id": student_a.pk, "content": "补一组数据"}, {"owner_id": student_b.pk, "content": "别人的"}]}, format="json"))
    made.update(meeting=meeting["id"], actions=[a["id"] for a in meeting["actions"]])
    made["equipment"] = created(boss.post("/api/equipment/", {"code": "EQ-1", "name": "相控阵仪"}, format="json"))["id"]
    made["booking"] = created(member.post("/api/bookings/", {
        "equipment_id": made["equipment"], "start_at": tomorrow.isoformat(), "end_at": (tomorrow + timedelta(hours=2)).isoformat()},
        format="json"))["id"]
    specimen = created(boss.post("/api/specimens/", {"code": "SP-1", "name": "焊接试板", "kind": "sample"}, format="json"))["id"]
    created(member.post(f"/api/specimens/{specimen}/borrow/", {"due_date": str(tomorrow.date())}, format="json"))
    created(boss.post("/api/consumables/", {"name": "耦合剂", "unit": "瓶", "safety_stock": 2}, format="json"))
    created(member.post("/api/purchases/", {"purpose": "买探头", "items": [{"name": "探头", "quantity": 1, "unit_price": "10.00"}]}, format="json"))
    created(member.post("/api/docs/", {"title": "SDK 手册", "category": "sdk", "description": "采集卡"}, format="json"))
    created(member.post("/api/achievements/", {
        "type": "paper", "title": "焊缝应力", "authors": "甲", "date": "2026-06-01", "status": "published", "member_ids": [student_a.pk]}, format="json"))
    made["record"] = created(member.post("/api/experiments/", {
        "title": f"{SECRET}实验", "date": "2026-12-01", "steps": f"{SECRET}步骤", "params": {"频率": "5 MHz"},
        "equipment_item_id": made["equipment"], "specimen_item_ids": [specimen]}, format="json"))["id"]
    created(member.post("/api/runs/", {"title": f"{SECRET}处理", "experiment_ids": [made["record"]]}, format="json"))
    User.objects.create_user("apply", name="申请人", group=manager.group, is_active=False, pending=True)
    Notification.objects.create(recipient=advisor, group=advisor.group, title="有新的实验记录", body=f"{SECRET}实验", link="/experiments/1")
    return made


@pytest.fixture
def chat(student_a, advisor):
    access = Access.objects.get_or_create(group=student_a.group, member=student_a, defaults={"changed_by": advisor})[0]
    talk = Conversation.objects.create(access=access, title="对比试件")
    usage = Usage.objects.create(access=access, request_id=uuid.uuid4(), model="test/model", state=Usage.State.DONE)
    turn = Turn.objects.create(conversation=talk, usage=usage, question="对比试件", answer="长" * 7000)
    return talk.pk, turn.pk


def test_every_tool_answers(api, client, book, lab, chat, week, student_a, manager, advisor):  # noqa: F811
    caller, _ = enable(api(advisor), student_a, advisor)
    book.add(caller, TODAY)
    book.add(caller, TODAY - timedelta(days=3), tokens=50, cost=.25)
    open_all()  # the AI fixtures bring their own selection
    Handoff.objects.create(member=student_a, group=student_a.group, label="实验室电脑", challenge="x", credential="x", seen_at=timezone.now())
    monday = str(this_monday())  # the week fixture hands in for it
    tokens = {user: connect(client, user) for user in (student_a, manager, advisor)}
    day = str(lab["tomorrow"].date())
    later = lab["tomorrow"] + timedelta(days=1)
    calls = [
        (student_a, "my_weekly_reports", {}), (student_a, "hand_in_weekly_report", {"week_start": monday, "replace": True}),
        (advisor, "group_weekly_reports", {"week_start": monday}), (advisor, "download_weekly_reports", {"week_start": monday}),
        (advisor, "remind_missing_weekly_reports", {"week_start": monday}),
        (student_a, "my_ai_usage", {"start": str(TODAY - timedelta(days=6)), "end": str(TODAY)}),
        (student_a, "find_my_ai_chats", {"search": "试件"}),
        (student_a, "read_my_ai_chat", {"chat": chat[0], "turn": chat[1], "offset": 6000}),  # the first answer is kept below
        (student_a, "read_my_ai_chat", {"chat": chat[0]}), (student_a, "my_computers", {}),
        (advisor, "group_ai_usage", {}), (advisor, "group_ai_usage", {"member": student_a.pk}),
        (student_a, "my_profile", {}), (student_a, "find_members", {"search": "s_a"}), (student_a, "find_members", {"kind": "phd"}),
        (student_a, "get_member", {"member": student_a.pk}), (student_a, "group_summary", {}), (manager, "list_signup_requests", {}),
        (student_a, "my_todo", {}), (advisor, "my_todo", {}), (student_a, "search_phase", {"query": "标定"}),
        (advisor, "list_notifications", {}), (student_a, "list_projects", {}), (student_a, "get_project", {"project": lab["project"]}),
        (student_a, "save_task", {"task": lab["task"], "status": "doing"}),
        (student_a, "save_task", {"project": lab["project"], "title": "写报告", "due_date": day}),
        (student_a, "list_meetings", {}), (student_a, "get_meeting", {"meeting": lab["meeting"]}),
        (student_a, "finish_action_item", {"action_item": lab["actions"][0]}),
        (student_a, "my_research_records", {"kind": "experiment"}), (student_a, "my_research_records", {"kind": "processing"}),
        (student_a, "get_my_research_record", {"kind": "experiment", "record": lab["record"]}),
        (student_a, "save_experiment_draft", {"record": lab["record"], "steps": "改过的步骤"}),
        (student_a, "save_experiment_draft", {"title": "新实验", "date": "2026-12-02"}),
        (student_a, "find_equipment", {"search": "相控阵"}),
        (student_a, "equipment_bookings", {"equipment": lab["equipment"], "start": day}), (student_a, "my_bookings", {}),
        (student_a, "book_equipment", {"equipment": lab["equipment"], "start_at": later.isoformat(),
                                       "end_at": (later + timedelta(hours=1)).isoformat()}),
        (student_a, "cancel_my_booking", {"booking": lab["booking"]}), (student_a, "find_specimens", {}),
        (student_a, "find_consumables", {"low": True}), (student_a, "my_purchases", {}), (student_a, "search_knowledge", {"search": "SDK"}),
        (student_a, "find_achievements", {"mine": True, "year": 2026}),
    ]
    answers, broken = {}, []
    for user, name, arguments in calls:
        cache.clear()  # not the limit is tested here
        answer, error = use(client, tokens[user], name, **arguments)
        answers.setdefault((user.username, name), answer)
        if error or isinstance(answer, dict) and answer.get("items") == [] and arguments != {"kind": "phd"}:
            broken.append((name, answer))
    assert not broken, "\n".join(map(str, broken))
    tested_elsewhere = {"comment_on_weekly_report", "download_weekly_report_template", "my_ai_requests",  # the last one below
                        "list_group_skills", "read_group_skill"}  # test_skills.py
    assert {name for _, name, _ in calls} | tested_elsewhere == set(registry.TOOLS)

    usage = answers["s_a", "my_ai_usage"]
    assert usage["last_30_days"] == {"tokens": 150, "cost": .75} and usage["range"]["tokens"] == 150
    assert answers["adv", "group_ai_usage"]["members"][0]["tokens"] == 150
    assert len(answers["s_a", "read_my_ai_chat"]["answer"]) == 1000 and "note" not in answers["s_a", "read_my_ai_chat"]
    assert answers["s_a", "my_todo"]["action_items"][0]["content"] == "补一组数据"
    assert answers["s_a", "my_computers"]["computers"][0]["name"] == "实验室电脑"
    assert answers["adv", "my_todo"]["to_review"]["weekly_reports_missing"]["due"] < str(timezone.localdate() + timedelta(days=1))
    assert answers["s_a", "find_specimens"]["items"][0]["borrowed_by"] == "s_a"
    assert answers["s_a", "equipment_bookings"]["booked"][0]["member"] == "s_a"
    project = answers["s_a", "get_project"]
    assert (project["open_tasks_count"], project["milestones_count"]) == (1, 1) and project["milestones"][0]["done_at"]
    # the whole text: a client that saw a part would write back only that part
    assert (project["open_tasks"][0]["description"], project["open_tasks"][0]["description_cut"]) == ("说明" * 1000, False)
    record = answers["s_a", "get_my_research_record"]
    assert (record["equipment_code"], record["specimens"]) == ("EQ-1", [{"code": "SP-1", "name": "焊接试板"}])


def test_own_ai_requests(client, ledger, student_a, student_b):  # noqa: F811
    open_all()
    answer, error = use(client, connect(client, student_a), "my_ai_requests")
    row = answer["items"][0]
    assert not error and (answer["count"], answer["more"]) == (1, False)
    assert (row["from"], row["ok"], row["duration_ms"], row["cost"]) == ("网页 AI", True, 1110, .0023)
    assert "private" not in json.dumps(answer) and "phase-web" not in json.dumps(answer)
    assert use(client, connect(client, student_b), "my_ai_requests")[0]["items"] == []
    text, error = use(client, connect(client, student_a), "my_ai_requests", model="none/such")
    assert error and "不代表没有调用过" in text


def test_nothing_reads_as_none_or_as_done_when_it_is_not(client, api, lab, student_a, student_b, manager, advisor):
    member, boss, teacher = (connect(client, user) for user in (student_a, manager, advisor))
    # A manager may not know who has handed in, and says nothing about it.
    assert set(use(client, boss, "my_todo")[0]["to_review"]) == {"purchases", "purchases_count"}
    assert "weekly_reports_missing" in use(client, teacher, "my_todo")[0]["to_review"]
    next_one = created(api(manager).post("/api/meetings/", {"date": str(lab["tomorrow"].date()), "title": "下次"}, format="json"))["id"]
    ActionItem.objects.filter(pk=lab["actions"][0]).update(done_at=timezone.now(), carried_to=next_one)
    item = use(client, member, "get_meeting", meeting=lab["meeting"])[0]["action_items"][0]
    assert item["carried_to"] == str(lab["tomorrow"].date())
    created(api(manager).post("/api/equipment/", {"code": "EQ-2", "name": "坏的", "status": "repair"}, format="json"))
    assert [e["code"] for e in use(client, member, "find_equipment", idle=True)[0]["items"]] == ["EQ-1"]
    User.objects.filter(pk=advisor.pk).update(identity="postdoc")
    found = use(client, member, "find_members", kind="postdoc")[0]["items"]
    assert [(p["kind"], p["identity"]) for p in found] == [("导师", "博士后")]
    past = timezone.now() - timedelta(days=2)
    Booking.objects.filter(pk=lab["booking"]).update(user=manager, start_at=past, end_at=past + timedelta(hours=1))
    assert use(client, boss, "cancel_my_booking", booking=lab["booking"]) == ("预约已开始，不能取消", True)


def test_an_advisor_gets_nothing_a_student_wrote(client, lab, advisor):
    """The words stand in a student's records; the page shows them to the advisor, the tools do not."""
    token = connect(client, advisor)
    answers = [use(client, token, "search_phase", query=SECRET), use(client, token, "list_notifications", all=True), use(client, token, "my_todo"),
               use(client, token, "my_research_records", kind="experiment"),
               use(client, token, "get_my_research_record", kind="experiment", record=lab["record"]),
               use(client, token, "save_experiment_draft", record=lab["record"], steps="x")]
    assert SECRET not in json.dumps(answers, ensure_ascii=False)
    assert [error for _, error in answers] == [False, False, False, False, True, True]


def test_nobody_reads_or_changes_what_is_not_theirs(client, lab, chat, student_b, other_advisor):
    for user in (student_b, other_advisor):
        token = connect(client, user)
        for name, arguments in {
            "read_my_ai_chat": {"chat": chat[0]}, "get_my_research_record": {"kind": "experiment", "record": lab["record"]},
            "cancel_my_booking": {"booking": lab["booking"]}, "finish_action_item": {"action_item": lab["actions"][0]},
            "save_experiment_draft": {"record": lab["record"], "title": "x"},
        }.items():
            if name in names(client, token):
                assert use(client, token, name, **arguments)[1], (user, name)
    outside = connect(client, other_advisor)
    assert use(client, outside, "get_project", project=lab["project"]) == ("没有找到，或本人无权查看", True)
    assert use(client, outside, "save_task", task=lab["task"], title="x")[1]


def test_no_contact_details_or_login_names(client, student_a, advisor):
    User.objects.filter(pk=student_a.pk).update(username="2026123456", name="", email="a@example.edu", phone="13800000000", wechat="wx-a")
    token = connect(client, advisor)
    text = json.dumps([use(client, token, "find_members"), use(client, token, "get_member", member=student_a.pk),
                       use(client, token, "group_summary"), use(client, connect(client, User.objects.get(pk=student_a.pk)), "my_profile")], ensure_ascii=False)
    assert f"成员 {student_a.pk}" in text
    assert not [value for value in ("2026123456", "a@example.edu", "13800000000", "wx-a") if value in text]
