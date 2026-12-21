import pytest

from core.models import AdminEvent

pytestmark = pytest.mark.django_db

URL = "/api/system/notice/"
ME = "/api/auth/me/"


def test_only_the_ops_account_sets_the_notice(api, ops, student_a, manager, advisor):
    for user in (None, student_a, manager, advisor):
        assert api(user).get(URL).status_code == 403
        assert api(user).put(URL, {"text": "停机"}, format="json").status_code == 403
    assert api(ops).get(URL).json() == {"text": "", "detail": "", "at": None}


def test_every_signed_in_account_sees_the_notice_until_it_is_taken_down(api, ops, student_a, other_manager):
    assert api(student_a).get(ME).json()["notice"] is None
    r = api(ops).put(URL, {"text": "  Phase 已更新\n到 v0.6.0 ", "detail": "1. 公告横幅\n2. 通知筛选"}, format="json")
    assert r.status_code == 200
    notice = r.json()
    assert notice["text"] == "Phase 已更新 到 v0.6.0" and notice["detail"] == "1. 公告横幅\n2. 通知筛选" and notice["at"]
    for user in (student_a, other_manager, ops):
        assert api(user).get(ME).json()["notice"] == notice

    # Saving the same words again is not a new notice: whoever closed it keeps it closed.
    assert api(ops).put(URL, {"text": "Phase 已更新 到 v0.6.0", "detail": "1. 公告横幅\n2. 通知筛选"}, format="json").json() == notice
    changed = api(ops).put(URL, {"text": "Phase 已更新 到 v0.6.0", "detail": "1. 公告横幅"}, format="json").json()
    assert changed["at"] != notice["at"]

    # Empty text takes it down, detail included.
    assert api(ops).put(URL, {"text": " ", "detail": "留着"}, format="json").json() == {"text": "", "detail": "", "at": None}
    assert api(student_a).get(ME).json()["notice"] is None
    assert [e.changes for e in AdminEvent.objects.filter(action="notice").order_by("pk")] == [
        [{"field": "公告", "old": None, "new": "Phase 已更新 到 v0.6.0"}, {"field": "公告详情", "old": None, "new": "已修改"}],
        [{"field": "公告详情", "old": None, "new": "已修改"}],
        [{"field": "公告", "old": "Phase 已更新 到 v0.6.0", "new": None}],
    ]
    # Not in the history of the mail settings, which share the row: only the row's creation is there.
    assert [e["type"] for e in api(ops).get("/api/system/mail/history/").json()] == ["created"]


def test_notice_length_limits(api, ops):
    assert api(ops).put(URL, {"text": "字" * 121}, format="json").status_code == 400
    assert api(ops).put(URL, {"text": "公告", "detail": "字" * 2001}, format="json").status_code == 400
    assert api(ops).put(URL, {"text": "字" * 120, "detail": "字" * 2000}, format="json").status_code == 200
