from datetime import timedelta

import pytest
from django.utils import timezone

from conftest import make_user
from equipment.models import Booking, Equipment
from inventory.models import Batch, Consumable, StockTxn
from reports.models import WeeklyReport
from reports.queries import current_week_start, due_week_start
from reports.tests.packages import owe_since
from research.models import Experiment
from specimens.models import Defect, Specimen, SpecimenLoan

pytestmark = pytest.mark.django_db


def report(owner, status, week_start=None):
    return WeeklyReport.objects.create(owner=owner, week_start=week_start or current_week_start(), status=status)


def test_student_sees_own_todos_only(api, project, student_a, student_b):
    report(student_a, WeeklyReport.Status.SUBMITTED)
    Experiment.objects.create(owner=student_a, project=project, title="mine", date="2026-11-16")
    Experiment.objects.create(owner=student_b, project=project, title="theirs", date="2026-11-16")

    data = api(student_a).get("/api/dashboard/").data
    assert [e["title"] for e in data["my"]["draft_experiments"]] == ["mine"]
    assert data["my"]["current_week_report"]["owner"]["id"] == student_a.id and data["my"]["report_owed"] is False
    assert api(student_b).get("/api/dashboard/").data["my"]["report_owed"] is True
    report(student_b, WeeklyReport.Status.DRAFT)  # from before packages: not handed in
    assert api(student_b).get("/api/dashboard/").data["my"]["report_owed"] is True
    owe_since(None)  # an advisor unticked them
    assert api(student_b).get("/api/dashboard/").data["my"]["report_owed"] is False
    assert data["supervisor"] is None


def test_advisor_sees_missing_and_pending_in_own_group(api, project, student_a, student_b, manager, advisor, other_group):
    outsider = make_user("outsider", other_group)
    owe_since(due_week_start())
    report(student_a, WeeklyReport.Status.SUBMITTED, due_week_start())
    report(outsider, WeeklyReport.Status.SUBMITTED, due_week_start())

    sup = api(advisor).get("/api/dashboard/").json()["supervisor"]
    assert sup["week_start"] == due_week_start().isoformat()
    # the manager is a student too (the 管理员 tag): one more weekly report to hand in
    assert sorted(u["id"] for u in sup["missing_reports"]) == sorted([student_b.id, manager.id])
    assert [r["owner"]["id"] for r in sup["pending_reviews"]] == [student_a.id]
    # a student with the 管理员 tag: purchases to review, but no weekly reports of others
    sup = api(manager).get("/api/dashboard/").json()["supervisor"]
    assert sup["missing_reports"] == sup["pending_reviews"] == []


def test_dashboard_requires_login(api, db):
    assert api().get("/api/dashboard/").status_code == 403


def test_borrowing_reminders_match_filters_preview_count_and_roles(
    api, group, other_group, student_a, student_b, manager, other_manager, advisor,
):
    today = timezone.localdate()

    def loan(code, borrower, due_date, returned=False):
        return SpecimenLoan.objects.create(
            specimen=Specimen.objects.create(group=borrower.group, code=code, name=code),
            borrower=borrower,
            due_date=due_date,
            returned_at=timezone.now() if returned else None,
        )

    late = loan("late", student_a, today - timedelta(days=1))
    due_today = loan("today", student_a, today)
    undated = loan("undated", student_a, None)
    loan("done", student_a, today - timedelta(days=2), returned=True)
    other_late = loan("other-student", student_b, today - timedelta(days=2))
    loan("other-group", other_manager, today - timedelta(days=3))
    Defect.objects.create(specimen=late.specimen, kind=Defect.Kind.CRACK, size_mm=2)

    own = api(student_a)
    data = own.get("/api/dashboard/").json()
    assert data["manager"] is None
    assert data["my"]["borrowed_specimens_count"] == 3
    cards = data["my"]["borrowed_specimens"]
    assert [(x["loan_id"], x["overdue"]) for x in cards] == [
        (late.pk, True), (due_today.pk, False), (undated.pk, False),
    ]
    assert all("defects" not in x["specimen"] and "borrower" not in x for x in cards)
    assert own.get("/api/specimens/?mine=1").json()["count"] == 3
    assert [row["id"] for row in own.get("/api/specimens/?mine=1&overdue=1").json()["results"]] == [late.specimen_id]

    mgr = api(manager)
    assert {x["id"] for x in mgr.get("/api/specimens/?overdue=1").json()["results"]} == {
        late.specimen_id, other_late.specimen_id,
    }
    for i in range(21):
        loan(f"more-{i:02d}", student_b, today - timedelta(days=3))
    reminders = mgr.get("/api/dashboard/").json()["manager"]
    assert reminders["overdue_loans_count"] == mgr.get("/api/specimens/?overdue=1").json()["count"] == 23
    assert len(reminders["overdue_loans"]) == 20
    assert all(x["borrower"]["id"] == student_b.pk for x in reminders["overdue_loans"])
    assert api(advisor).get("/api/dashboard/").json()["manager"] is None
    assert api(other_manager).get("/api/dashboard/").json()["manager"]["overdue_loans_count"] == 1


def test_calibration_reminders_match_filter_including_date_boundaries(api, group, other_group, manager):
    today = timezone.localdate()

    def equipment(code, due, status=Equipment.Status.AVAILABLE, lab=group):
        return Equipment.objects.create(group=lab, code=code, name=code, calibration_due=due, status=status)

    late = equipment("late", today - timedelta(days=1))
    now = equipment("today", today)
    edge = equipment("edge", today + timedelta(days=30))
    equipment("future", today + timedelta(days=31))
    equipment("none", None)
    equipment("retired", today, Equipment.Status.RETIRED)
    equipment("outside", today, lab=other_group)
    mgr = api(manager)
    reminders = mgr.get("/api/dashboard/").json()["manager"]
    listed = mgr.get("/api/equipment/?calibration_within=30").json()
    expected = [late.pk, now.pk, edge.pk]
    assert [x["id"] for x in reminders["calibration_due"]] == [x["id"] for x in listed["results"]] == expected
    assert reminders["calibration_due_count"] == listed["count"] == 3
    assert mgr.get("/api/equipment/?calibration_within=0").json()["count"] == 2
    assert mgr.get("/api/equipment/?calibration_within=-1").status_code == 400
    assert mgr.get("/api/equipment/?calibration_within=no").status_code == 400


def test_bookings_of_a_former_group_stay_out_of_sight(api, group, other_group, student_a):
    device = Equipment.objects.create(group=group, code="UT-001", name="超声探伤仪")
    start = timezone.now() + timedelta(hours=2)
    Booking.objects.create(equipment=device, user=student_a, start_at=start, end_at=start + timedelta(hours=1))
    assert len(api(student_a).get("/api/dashboard/").data["my"]["upcoming_bookings"]) == 1
    student_a.group = other_group  # moved to another group
    student_a.save()
    assert api(student_a).get("/api/dashboard/").data["my"]["upcoming_bookings"] == []


def test_all_previews_have_scoped_totals_and_no_extra_columns(api, group, advisor, manager, other_group):
    for i in range(22):
        make_user(f"missing-{i}", group)
    make_user("outside", other_group)
    owe_since(due_week_start())
    dashboard = api(advisor).get("/api/dashboard/").json()
    sup = dashboard["supervisor"]
    assert len(sup["missing_reports"]) == 20
    assert sup["missing_reports_count"] == 23  # the manager is also a student
    assert all(set(u) == {"id", "name"} for u in sup["missing_reports"])
    managed = api(manager).get("/api/dashboard/").json()
    assert managed["supervisor"]["missing_reports_count"] == 0
    assert managed["supervisor"]["pending_reviews_count"] == 0
    for section in (dashboard["my"], sup, managed["manager"]):
        for key, rows in section.items():
            if isinstance(rows, list):
                assert len(rows) == min(section[f"{key}_count"], 20)


def test_balances_count_items_and_batches_after_grouping(api, group, manager, other_group, django_assert_num_queries):
    from workbench.views import limited

    for i in range(22):
        item = Consumable.objects.create(
            group=group, name=f"试剂-{i:02d}", safety_stock=5 if i < 20 else 1, tracks_batches=True
        )
        batch = Batch.objects.create(consumable=item, batch_no="A", expires_on=timezone.localdate())
        for kind, qty in [("in", 3), ("out", -1)]:
            StockTxn.objects.create(consumable=item, batch=batch, handler=manager, quantity=qty, kind=kind)
    Consumable.objects.create(group=other_group, name="外组", safety_stock=5)
    with django_assert_num_queries(1):
        rows, count = limited(Consumable.objects.filter(group=group).order_by("name"))
    assert len(rows) == 20 and count == 22
    client = api(manager)
    data = client.get("/api/dashboard/").json()["manager"]
    assert data["low_stock_count"] == client.get("/api/consumables/?low=1").json()["count"] == 20
    assert len(data["low_stock"]) == 20
    assert len(data["expiring_batches"]) == 20
    assert data["expiring_batches_count"] == 22
    assert all(b["stock"] == 2 and b["consumable__name"].startswith("试剂") for b in data["expiring_batches"])


def test_personal_totals_exclude_other_users_and_split_ended_and_upcoming(api, group, project, student_a, student_b):
    device = Equipment.objects.create(group=group, code="D-1", name="仪器")
    now = timezone.now()
    for i in range(22):
        owner = student_a if i < 21 else student_b
        Experiment.objects.create(owner=owner, project=project, title=f"草稿{i}", date=now.date())
        for sign in (-1, 1):
            start = now + timedelta(hours=sign * (i + 1))
            Booking.objects.create(equipment=device, user=owner, start_at=start, end_at=start + timedelta(minutes=30))
    for user, total in ((student_a, 21), (student_b, 1)):
        mine = api(user).get("/api/dashboard/").json()["my"]
        for key in ("draft_experiments", "upcoming_bookings", "unreported_bookings"):
            assert len(mine[key]) == min(total, 20)
            assert mine[f"{key}_count"] == total
