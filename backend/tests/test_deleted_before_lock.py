"""A record may be deleted after the scoped lookup and before the write acquires its lock."""

import pytest
from rest_framework.generics import GenericAPIView

from meetings.models import ActionItem, Meeting
from procurement.models import Attachment, Fund, PurchaseRequest, Reimbursement
from reports.models import WeeklyReport

pytestmark = pytest.mark.django_db


def delete_after_lookup(monkeypatch, parent=None):
    get_object = GenericAPIView.get_object

    def then_deleted(view):
        obj = get_object(view)
        target = parent or obj
        type(target).objects.filter(pk=target.pk).delete()
        return obj

    monkeypatch.setattr(GenericAPIView, "get_object", then_deleted)


@pytest.mark.parametrize("path, draft", [
    ("experiments", {"title": "试验", "date": "2026-12-21"}),
    ("runs", {"title": "处理"}),
    ("purchases", {"purpose": "耗材"}),
])
def test_save_deleted_draft(api, student_a, monkeypatch, path, draft):
    client = api(student_a)
    url = f"/api/{path}/"
    pk = client.post(url, draft, format="json").data["id"]
    delete_after_lookup(monkeypatch)
    assert client.patch(f"{url}{pk}/", draft, format="json").status_code == 404


@pytest.mark.parametrize("act", ["read", "feedback"])
def test_review_after_report_deleted(api, student_a, advisor, monkeypatch, act):
    report = WeeklyReport.objects.create(owner=student_a, week_start="2026-12-21", status="submitted")
    delete_after_lookup(monkeypatch)
    body = {"content": "补一张误差图"} if act == "feedback" else {}
    assert api(advisor).post(f"/api/reports/{report.pk}/{act}/", body, format="json").status_code == 404


def test_complete_action_after_meeting_deleted(api, student_a, manager, group, monkeypatch):
    meeting = Meeting.objects.create(group=group, created_by=manager, date="2026-12-21")
    item = ActionItem.objects.create(meeting=meeting, owner=student_a, content="补测")
    delete_after_lookup(monkeypatch, meeting)
    assert api(student_a).post(f"/api/action-items/{item.pk}/done/", {"done": True}).status_code == 404


@pytest.mark.parametrize("kind", ["purchase", "reimbursement"])
def test_delete_attachment_after_parent_deleted(api, student_a, group, monkeypatch, kind):
    if kind == "purchase":
        parent = PurchaseRequest.objects.create(owner=student_a)
    else:
        fund = Fund.objects.create(group=group, code="F", name="测试经费")
        parent = Reimbursement.objects.create(
            owner=student_a, fund=fund, category="consumable", amount=1, occurred_on="2026-12-21",
        )
    attachment = Attachment.objects.create(
        **{kind: parent}, uploaded_by=student_a, name="a.pdf", size=1, file="a.pdf",
    )
    delete_after_lookup(monkeypatch, parent)
    assert api(student_a).delete(f"/api/attachments/{attachment.pk}/").status_code == 404
