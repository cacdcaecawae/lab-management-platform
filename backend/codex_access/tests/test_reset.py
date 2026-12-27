from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import timedelta
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.db import connections
from django.utils import timezone

from codex_access import magpie, shared
from codex_access.models import CodexGrant
from core import ai_gateway
from core.models import AdminEvent

from .test_access import BASE, check, gateway, issue, save_quota
from .site import setup_ai, update_ai


def member(client, user):
    rows = client.get(BASE + "overview/", secure=True).data["members"]
    return next(row for row in rows if row["id"] == user.pk)


def reset(client, row, **extra):
    return client.post(f"{BASE}members/{row['id']}/reset/", {
        "revision": row["revision"], "window": row.get("reset_window"), **extra,
    }, secure=True, format="json")


def used(period="month", cost=500):
    now = timezone.now()
    return {"period": period, "cost": cost, "costLimit": 500, "calls": 1,
            "start": (now - timedelta(days=1)).isoformat(), "reset": (now + timedelta(days=2)).isoformat()}


@pytest.mark.parametrize("period", ["week", "month"])
def test_reset_one_window_preserves_ledger_credentials_and_schedule(
        api, advisor, student_a, student_b, gateway, monkeypatch, period):
    teacher, student = api(advisor), api(student_a)
    assert save_quota(teacher, student_a, {"period": period, "amount": 500}).data["synced"]
    key = issue(student).data["key"]
    assert issue(api(student_b)).status_code == 201
    entry = gateway[0]
    entry["used"] = used(period)
    entry["spend"]["month"]["cost"] = 500
    original = magpie.request
    writes = []

    def send(action="", **fields):
        if action:
            writes.append((action, fields))
            stamp = timezone.now().isoformat()
            entry["limit"]["since"] = stamp
            entry["used"].update(start=stamp, cost=0, calls=0)
        return original()

    monkeypatch.setattr(magpie, "request", send)
    before = member(teacher, student_a)
    other = member(teacher, student_b)
    assert reset(teacher, before).status_code == 200
    after = member(teacher, student_a)
    assert after["quota"]["used"] == 0
    assert after["quota"]["since"].isoformat() == entry["limit"]["since"]
    assert after["quota"]["reset"] == before["quota"]["reset"]
    assert after["quota"]["amount"] == 500 and after["quota"]["period"] == period
    assert after["usage"] == before["usage"] and after["usage"]["month"]["cost"] == 500
    assert not after["reset_at"] and not after.get("reset_window")
    assert after["revision"] != before["revision"] and member(teacher, student_b) == other
    assert check(api(), key) == 204
    assert AdminEvent.objects.filter(action="reset_budget", target_id=student_a.pk, outcome="applied").count() == 1
    assert reset(teacher, before).status_code == 409
    assert writes == [("reset-limit-key", {"key": entry["id"]})]


@pytest.fixture
def partially_used(api, manager, student_a, gateway):
    client = api(manager)
    assert save_quota(client, student_a, {"period": "month", "amount": 500}).data["synced"]
    assert issue(api(student_a)).status_code == 201
    gateway[0]["used"] = used(cost=300)
    return member(client, student_a)


def test_batch_groups_independent_resets_and_conflicts(
        api, manager, advisor, student_a, student_b, ops, gateway, partially_used, monkeypatch):
    teacher, viewer = api(manager), api(ops)
    assert save_quota(teacher, student_b, {"period": "week", "amount": 500}).data["synced"]
    assert issue(api(student_b)).status_code == 201
    gateway[1]["used"] = used("week")
    weekly = member(teacher, student_b)
    original, writes = magpie.request, []

    def send(action="", **fields):
        if action:
            writes.append((action, fields))
            entry = next(k for k in gateway if k["id"] == fields["key"])
            stamp = timezone.now().isoformat()
            entry["limit"]["since"] = stamp
            entry["used"].update(start=stamp, cost=0)
        return original()

    monkeypatch.setattr(magpie, "request", send)
    batch = str(uuid4())
    assert reset(api(student_a), partially_used, batch=batch).status_code == 403
    assert reset(teacher, partially_used, batch=str(uuid4()), members=[student_b.pk]).status_code == 400
    assert reset(teacher, partially_used, batch=batch).data == {"synced": True}
    gateway[1]["used"]["cost"] += 1
    assert reset(teacher, weekly, batch=batch).status_code == 409
    assert member(teacher, student_a)["quota"]["used"] == 0
    assert member(teacher, student_b)["quota"]["used"] == 501
    assert writes == [("reset-limit-key", {"key": gateway[0]["id"]})]
    events = "/api/system/events/"
    result = viewer.get(events, {"action": "reset_budget", "outcome": "conflict"}).data
    group = result["results"][0]
    assert group["batch_label"] == "批量重置本期额度"
    assert group["totals"] == {"applied": 1, "conflict": 1}
    details = viewer.get(events, {"batch": group["batch"]}).data["results"]
    assert {r["target_id"] for r in details} == {student_a.pk, student_b.pk}
    assert reset(api(advisor), member(teacher, student_b), batch=batch).data == {"synced": True}
    assert AdminEvent.objects.filter(batch=group["batch"]).count() == 2
    assert writes[-1] == ("reset-limit-key", {"key": gateway[1]["id"]})


def test_reset_requires_a_single_current_window_and_group_supervisor(
        api, manager, student_a, student_b, ops, other_advisor, gateway, partially_used, monkeypatch):
    row, teacher = partially_used, api(manager)
    path = f"{BASE}members/{student_a.pk}/reset/"
    assert "reset_window" not in member(api(student_a), student_a)
    assert reset(api(student_a), row).status_code == 403
    assert reset(api(ops), row).status_code == 403
    update_ai(groups=[str(manager.group_id), str(other_advisor.group_id)])
    assert reset(api(other_advisor), row).status_code == 404
    assert reset(teacher, member(teacher, student_b)).status_code == 409
    assert teacher.post(path, {}, format="json").status_code == 403
    for data in ({"batch": "all"}, {"quota": {}}, {"key": gateway[0]["id"]}):
        payload = {"revision": row["revision"], "window": row["reset_window"], **data}
        assert teacher.post(path, payload, secure=True, format="json").status_code == 400
    original = magpie.request
    monkeypatch.setattr(magpie, "request", lambda: original())  # no action permitted
    assert reset(teacher, {**row, "revision": "old"}).status_code == 409
    assert reset(teacher, {**row, "reset_window": None}).status_code == 409
    monkeypatch.setattr(shared, "restore_pending", lambda: True)
    assert reset(teacher, row).status_code == 409
    monkeypatch.setattr(shared, "restore_pending", lambda: False)
    for patch in ({"sync_pending": True}, {"pending_amount": 0}, {"quota_amount": 0}):
        CodexGrant.objects.update(**patch)
        assert reset(teacher, row).status_code == 409
        CodexGrant.objects.update(sync_pending=False, pending_amount=None, quota_amount=50000)
    student_a.is_active = False
    student_a.save()
    assert reset(teacher, member(teacher, student_a)).status_code == 409


def test_stale_or_unconfirmed_gateway_state_is_not_reset(
        api, manager, gateway, partially_used, monkeypatch):
    teacher, entry = api(manager), gateway[0]
    original = magpie.request
    monkeypatch.setattr(magpie, "request", lambda: original())
    for change in ({"cost": 0}, {"cost": 301}, {"cost": None}, {"period": "week"}, {"start": "invalid"},
                   {"costLimit": 600}, {"start": (timezone.now() + timedelta(hours=1)).isoformat()},
                   {"reset": (timezone.now() + timedelta(days=7)).isoformat()}):
        with monkeypatch.context() as patch:
            patch.setitem(entry, "used", {**entry["used"], **change})
            assert reset(teacher, partially_used).status_code == 409
    for key, value in (("used", None), ("moreLimits", [{"period": "week", "cost": 10}]), ("off", True),
                       ("limit", {"period": "month", "cost": 600}), ("mcp", [])):
        with monkeypatch.context() as patch:
            patch.setitem(entry, key, value)
            assert reset(teacher, partially_used).status_code == 409
    gateway.append({**entry, "name": "another"})
    assert reset(teacher, partially_used).status_code == 409
    gateway.clear()
    assert reset(teacher, partially_used).status_code == 503
    assert not CodexGrant.objects.get().pending_reset_start


def test_expiring_window_is_not_sent(api, manager, student_a, gateway, partially_used, monkeypatch):
    teacher, original = api(manager), magpie.request
    monkeypatch.setattr(magpie, "request", lambda: original())
    gateway[0]["used"]["reset"] = (timezone.now() + timedelta(seconds=4)).isoformat()
    assert reset(teacher, member(teacher, student_a)).status_code == 409
    assert not CodexGrant.objects.get().pending_reset_start


def test_previous_reset_is_not_this_period_and_monthly_spend_cannot_replace_live_usage(
        api, manager, student_a, gateway, partially_used):
    entry = gateway[0]
    entry["limit"]["since"] = (timezone.now() - timedelta(days=15)).isoformat()
    before = member(api(manager), student_a)
    assert "since" not in before["quota"] and before["reset_window"]["used"] == 300
    del entry["used"]
    after = member(api(manager), student_a)
    assert after["usage"]["month"]["cost"] == .5
    assert after["quota"]["used"] is None and "reset_window" not in after


@pytest.mark.parametrize("status", [404, 405])
def test_reset_only_recognizes_a_missing_endpoint_on_the_reset_write(group, status, monkeypatch):
    setup_ai(group)
    monkeypatch.setattr(ai_gateway, "exchange", lambda *args: nullcontext(SimpleNamespace(status=status)))
    with pytest.raises(magpie.ResetUnsupported):
        magpie.request("reset-limit-key", key="demo")
    with pytest.raises(magpie.Unavailable) as error:
        magpie.request()
    assert type(error.value) is magpie.Unavailable


@pytest.mark.parametrize("applied", [False, True])
def test_lost_reply_only_reads_back_and_never_replays(
        api, manager, student_a, gateway, partially_used, monkeypatch, applied):
    teacher, entry, original = api(manager), gateway[0], magpie.request
    calls = []

    def interrupted(action="", **fields):
        calls.append(action)
        if action:
            if applied:
                stamp = timezone.now().isoformat()
                entry["limit"]["since"] = stamp
                entry["used"].update(start=stamp, cost=2)  # already charged again
            raise magpie.Unavailable()
        return original()

    monkeypatch.setattr(magpie, "request", interrupted)
    assert reset(teacher, partially_used).data == {"synced": applied}
    assert calls == ["", "reset-limit-key", ""]
    event = AdminEvent.objects.get(action="reset_budget")
    assert event.outcome == ("applied" if applied else "pending")
    assert event.changes[0] == {"field": "本期已用", "old": 300, "new": 0}
    assert shared.active(student_a).exists()
    after = member(teacher, student_a)
    if applied:
        assert after["quota"]["used"] == 2 and after["reset_window"]["used"] == 2
        assert not CodexGrant.objects.get().pending_reset_start
    else:
        assert after["reset_pending"] and "reset_window" not in after
        with monkeypatch.context() as patch:
            def offline():
                raise magpie.Unavailable()
            patch.setattr(magpie, "request", offline)
            assert member(teacher, student_a)["reset_pending"]
        assert reset(teacher, {**partially_used, "revision": after["revision"]}).status_code == 409
        entry["used"]["start"] = timezone.now().isoformat()
        later = member(teacher, student_a)
        assert not later.get("reset_pending") and later["reset_window"]
    assert reset(teacher, partially_used).status_code == 409
    assert calls.count("reset-limit-key") == 1


@pytest.mark.parametrize("error", [magpie.ResetUnsupported, magpie.NotSent])
def test_known_rejection_clears_hold(api, manager, student_a, partially_used, monkeypatch, error):
    teacher = api(manager)
    original = magpie.request

    def rejected(action="", **fields):
        if action:
            raise error()
        return original()

    monkeypatch.setattr(magpie, "request", rejected)
    assert reset(teacher, partially_used).status_code == 503
    assert not CodexGrant.objects.get().pending_reset_start
    assert member(teacher, student_a)["reset_window"] == partially_used["reset_window"]
    assert AdminEvent.objects.get(action="reset_budget").outcome == "failed"


@pytest.mark.django_db(transaction=True)
def test_simultaneous_resets_commit_hold_then_send_once(
        api, advisor, manager, student_a, gateway, partially_used, monkeypatch):
    entered, resume = Event(), Event()
    original, entry = magpie.request, gateway[0]
    writes = []

    def delayed(action="", **fields):
        if action:
            writes.append(action)
            entered.set()
            assert resume.wait(10)
            stamp = timezone.now().isoformat()
            entry["limit"]["since"] = stamp
            entry["used"].update(start=stamp, cost=0)
        return original()

    def submit(user):
        try:
            return reset(api(user), partially_used).status_code
        finally:
            connections.close_all()

    monkeypatch.setattr(magpie, "request", delayed)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(submit, manager)
        try:
            assert entered.wait(10)
            assert member(api(advisor), student_a)["reset_pending"]
            assert AdminEvent.objects.get(action="reset_budget").outcome == "pending"
            other = pool.submit(submit, advisor)
        finally:
            resume.set()
        assert first.result(timeout=10) == 200
        assert other.result(timeout=10) == 409
    assert writes == ["reset-limit-key"]
