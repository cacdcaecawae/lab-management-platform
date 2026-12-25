"""Who sees which reports, who owes one, and the advisor's week."""
from datetime import date, timedelta

import pytest
from django.utils import timezone

from accounts.models import User, this_monday
from conftest import make_user
from datasets.models import Dataset
from reports.models import ReportFeedback, ReportFile, WeeklyReport
from reports.queries import due_week_start
from reports.tests.packages import owe_since
from research.models import Experiment, ProcessingRun

pytestmark = pytest.mark.django_db

URL = "/api/reports/"
MONDAY = date(2026, 11, 16)
S = WeeklyReport.Status


def report(owner, week_start=MONDAY, **fields):
    return WeeklyReport.objects.create(owner=owner, week_start=week_start, **{"status": S.SUBMITTED, **fields})


def url(r, suffix=""):
    return f"{URL}{r.id}/{suffix}"


# --- reading ------------------------------------------------------------------------------------


def test_list_scope_and_filters(api, student_a, student_b, advisor, other_advisor):
    a = report(student_a)
    b = report(student_b, status=S.REVIEWED)
    assert [x["id"] for x in api(student_a).get(URL).data["results"]] == [a.id]
    assert {x["id"] for x in api(advisor).get(URL).data["results"]} == {a.id, b.id}
    assert [x["id"] for x in api(advisor).get(URL, {"status": "submitted"}).data["results"]] == [a.id]
    assert [x["id"] for x in api(advisor).get(URL, {"owner": student_b.id}).data["results"]] == [b.id]
    assert api(advisor).get(URL, {"week_start": "2026-11-09"}).data["count"] == 0
    assert api(other_advisor).get(URL).data["count"] == 0
    assert api(advisor).get(URL, {"owner": "abc"}).status_code == 400
    assert api(advisor).get(URL, {"status": "nope"}).status_code == 400


def test_list_query_count_does_not_grow(api, project, group, advisor, django_assert_max_num_queries):
    for i in range(5):
        owner = make_user(f"s_{i}", group)
        r = report(owner)
        r.experiments.add(Experiment.objects.create(owner=owner, project=project, title="e", date=MONDAY))
        r.datasets.add(Dataset.objects.create(owner=owner, project=project, name="d"))
        r.runs.add(ProcessingRun.objects.create(owner=owner, project=project, title="r"))
        ReportFeedback.objects.create(report=r, author=advisor)
    client = api(advisor)
    with django_assert_max_num_queries(10 + 1) as queries:
        assert client.get(URL).data["count"] == 5
    assert sum("core_modulesettings" in q["sql"] for q in queries) == 1


def test_only_the_owner_and_the_groups_advisors_read(api, student_a, student_b, manager, advisor, other_advisor):
    target = report(student_a)
    for reader in (student_a, advisor):
        assert api(reader).get(url(target)).data["package"] is None
    # a student with the 管理员 tag too: not other students' weekly reports, no feedback, no digest, no settings
    for outsider in (student_b, manager, other_advisor):
        assert api(outsider).get(url(target)).status_code == 404
    for page in ("digest/", "reporters/"):
        assert api(manager).get(URL + page).status_code == 403


def test_written_reports_stay_readable_and_nothing_else(api, student_a, student_b, advisor):
    old = report(student_a, goals="超声兰姆波标定", status=S.REVIEWED)
    kept = ReportFile(report=old, name="图.txt", size=3, uploaded_by=student_a)
    from django.core.files.base import ContentFile
    kept.file.save("图.txt", ContentFile(b"abc"))
    client = api(student_a)
    shown = client.get(url(old)).data
    assert shown["goals"] == "超声兰姆波标定" and shown["files"][0]["name"] == "图.txt"
    assert b"".join(client.get(shown["files"][0]["url"]).streaming_content) == b"abc"
    assert api(student_b).get(shown["files"][0]["url"]).status_code == 404
    assert client.post(URL, {"week_start": "2026-11-23"}, format="json").status_code == 405
    for method in (client.patch, client.put, client.delete):
        assert method(url(old)).status_code == 405
    assert client.delete(shown["files"][0]["url"]).status_code == 405
    assert [x["id"] for x in api(advisor).get(URL, {"search": "兰姆波"}).data["results"]] == [old.id]


# --- who owes one -------------------------------------------------------------------------------


def test_from_which_week_someone_owes(group, ops, api):
    monday = this_monday()
    student = make_user("new", group)
    other = make_user("other", group, User.Role.OTHER)
    away = make_user("away", group, is_active=False)
    teacher = make_user("teacher", group, User.Role.ADVISOR)
    assert [u.reports_since for u in (student, other, away, teacher)] == [monday, None, None, None]
    earlier = monday - timedelta(days=70)
    User.objects.update(reports_since=earlier)

    def saved(user, **values):
        user = User.objects.get(pk=user.pk)
        for name, value in values.items():
            setattr(user, name, value)
        user.save(update_fields=list(values) if values else None)
        return User.objects.get(pk=user.pk).reports_since

    assert saved(student) == saved(student, last_login=timezone.now()) == saved(student, name="改名") == earlier
    assert saved(away, is_active=True) == monday  # joins, or comes back: not the weeks before
    assert saved(student, role="other") is None and saved(student, role="student") == monday
    assert saved(other, name="改名") == earlier  # an advisor asked them for one
    assert saved(other, role="advisor") is None


def test_an_approved_application_owes_from_that_week(api, group, manager):
    applicant = make_user("applicant", group, is_active=False, pending=True)
    assert applicant.reports_since is None
    assert api(manager).post("/api/members/approve/", {"ids": [applicant.pk]}, format="json").status_code == 200
    applicant.refresh_from_db()
    assert applicant.reports_since == this_monday()


def test_missed_weeks(api, group, student_a, student_b, advisor, other_advisor):
    monday = this_monday()
    weeks = [monday - timedelta(days=7 * n) for n in range(5)]
    owe_since(weeks[3])
    report(student_a, weeks[2])
    report(student_a, weeks[1], status=S.DRAFT)
    mine = api(student_a).get(f"{URL}owed/").data
    assert mine == {"required": True, "weeks": [weeks[1], weeks[3]], "template": ""}  # neither this week nor before
    assert api(advisor).get(f"{URL}owed/", {"owner": student_a.pk}).data["weeks"] == mine["weeks"]
    assert api(advisor).get(f"{URL}owed/").data["required"] is False
    assert api(student_b).get(f"{URL}owed/", {"owner": student_a.pk}).status_code == 404
    assert api(other_advisor).get(f"{URL}owed/", {"owner": student_a.pk}).status_code == 404


def test_the_advisor_says_who_owes_one(api, group, other_group, student_a, student_b, manager, advisor, other_advisor):
    other = make_user("guest", group, User.Role.OTHER)
    gone = make_user("gone", group, is_active=False)
    outsider = make_user("s_out", other_group)
    owe_since(MONDAY)
    client = api(advisor)
    listed = {m["id"]: m["required"] for m in client.get(f"{URL}reporters/").data}
    assert listed == {student_a.pk: True, student_b.pk: True, manager.pk: True, other.pk: False}
    changes = [{"id": student_a.pk, "required": False}, {"id": student_b.pk, "required": True}, {"id": other.pk, "required": True}]
    r = client.patch(f"{URL}reporters/", changes, format="json")
    assert {m["id"]: m["required"] for m in r.data} == {student_a.pk: False, student_b.pk: True, manager.pk: True, other.pk: True}
    since = dict(User.objects.values_list("pk", "reports_since"))
    assert (since[student_a.pk], since[student_b.pk], since[other.pk]) == (None, MONDAY, this_monday())
    for stranger in (outsider, gone, advisor):
        assert client.patch(f"{URL}reporters/", [{"id": stranger.pk, "required": True}], format="json").status_code == 400
    assert api(student_a).patch(f"{URL}reporters/", changes, format="json").status_code == 403
    assert api(student_a).get(f"{URL}owed/").data == {"required": False, "weeks": [], "template": ""}


# --- the advisor's week -------------------------------------------------------------------------


def test_the_week_turns_over_on_saturday(monkeypatch):
    for day, monday in ((18, 7), (19, 14), (20, 14), (21, 14), (25, 14), (26, 21)):
        noon = timezone.make_aware(timezone.datetime(2026, 12, day, 12))
        monkeypatch.setattr(timezone, "now", lambda noon=noon: noon)
        assert due_week_start() == date(2026, 12, monday), day


def test_digest(api, group, other_group, student_a, student_b, manager, advisor, other_advisor):
    student_c = make_user("s_c", group)
    newcomer = make_user("s_new", group)
    free = make_user("s_free", group)
    outsider = make_user("s_out", other_group)
    owe_since(MONDAY)
    User.objects.filter(pk=newcomer.pk).update(reports_since=MONDAY + timedelta(days=7))
    User.objects.filter(pk=free.pk).update(reports_since=None)
    r_a = report(student_a)
    report(student_b, status=S.DRAFT)
    r_c = report(student_c, status=S.REVIEWED)
    r_free = report(free)  # not asked, still read
    report(student_a, MONDAY - timedelta(days=70))  # a late one in a week nobody opens
    report(outsider)

    body = api(advisor).get(f"{URL}digest/", {"week_start": "2026-11-16"}).json()
    assert body["week_start"] == "2026-11-16"
    assert [r["id"] for r in body["reports"]] == [r_a.id, r_c.id, r_free.id]
    assert [m["name"] for m in body["missing"]] == ["mgr", "s_b"]
    assert body["unread"] == [{"week_start": "2026-11-16", "count": 2}, {"week_start": "2026-09-07", "count": 1}]
    assert api(advisor).get(f"{URL}digest/").json()["week_start"] == due_week_start().isoformat()

    other = api(other_advisor).get(f"{URL}digest/", {"week_start": "2026-11-16"}).json()
    assert [r["owner"]["id"] for r in other["reports"]] == [outsider.id]
    assert other["missing"] == [] and other["unread"] == [{"week_start": "2026-11-16", "count": 1}]
    assert api(advisor).get(f"{URL}digest/", {"week_start": "2026-11-18"}).status_code == 400
    assert api(student_a).get(f"{URL}digest/", {"week_start": "2026-11-16"}).status_code == 403
