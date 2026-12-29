from uuid import uuid4

from django.utils import timezone

from codex_access import dashboard, magpie
from codex_access.models import CodexGrant
from conftest import make_user
from core.models import AdminEvent, ModuleSettings

from .site import update_ai
from .test_access import BASE, gateway
from .test_activity import TODAY, book, enable
from .test_reset import partially_used
from .test_shared import BUDGET, SERVICE, site

DASHBOARD = SERVICE + "dashboard/"
MEMBERS = SERVICE + "overview/"


def target(person):
    return f"{SERVICE}groups/{person.group_id}/members/{person.pk}/"


def test_only_ops_can_manage_across_groups(api, gateway, student_a, manager, advisor, other_manager, ops):
    for user in (student_a, manager, advisor, other_manager):
        client = api(user)
        assert client.get(DASHBOARD, secure=True).status_code == 403
        assert client.get(MEMBERS, secure=True).status_code == 403
        assert client.patch(target(student_a), {}, secure=True).status_code == 403
        assert client.post(target(student_a) + "reset/", {}, secure=True).status_code == 403
    operator = api(ops)
    assert operator.get(BASE + "dashboard/", secure=True).status_code == 403
    assert operator.get(DASHBOARD, {"callerKey": "other"}, secure=True).status_code == 404
    assert operator.get(MEMBERS, {"group_id": "unknown"}, secure=True).status_code == 404
    assert operator.patch(target(student_a), {"recover": True, "quota": BUDGET, "revision": None},
                          format="json", secure=True).status_code == 400
    assert not gateway and not CodexGrant.objects.exists()


def test_site_totals_only_include_current_verified_grants(api, book, gateway, manager, student_a, other_manager, ops):
    update_ai(groups=[str(manager.group_id), str(other_manager.group_id)])
    one, = enable(api(manager), student_a)
    two, = enable(api(other_manager), other_manager)
    book.add(one, TODAY, tokens=17)
    book.add(two, TODAY, tokens=32, model="test/cross")
    book.add("unrelated", TODAY, tokens=87654, model="other/private")
    make_user("pending", manager.group, pending=True, is_active=False)
    operator = api(ops)
    response = operator.get(DASHBOARD, secure=True)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    rows = {m["id"]: m for m in response.json()["members"]}
    assert set(rows) == {manager.pk, student_a.pk, other_manager.pk}
    assert rows[other_manager.pk]["group_id"] == str(other_manager.group_id)
    assert rows[student_a.pk]["group_id"] == str(student_a.group_id)
    assert sum(d["tokens"] for m in rows.values() for d in m["days"]) == 49
    assert sum(p["period"] == "today" for p in book.asked) == 1
    local = api(manager).get(BASE + "dashboard/", secure=True)
    assert b"test/cross" not in local.content and b"group_id" not in local.content
    for response in (response, operator.get(MEMBERS, secure=True)):
        for secret in (b"unrelated", b"other/private", one.encode(), two.encode(), b"suffix", b"issued_at", b"sealed_key"):
            assert secret not in response.content
    old_path = target(student_a)
    student_a.group = other_manager.group
    student_a.save(update_fields=["group"])
    assert operator.patch(old_path, {"revision": None, "quota": BUDGET}, format="json", secure=True).status_code == 404
    rows = operator.get(DASHBOARD, secure=True).json()["members"]
    assert next(r for r in rows if r["id"] == student_a.pk)["days"] == []
    gateway[1]["name"] = "mismatch"
    dashboard.cache.clear()
    partial = operator.get(DASHBOARD, secure=True).json()
    assert partial["incomplete"] and all(m["id"] != other_manager.pk for m in partial["members"])


def test_overview_does_not_trust_an_ambiguous_gateway_identity(api, gateway, ops, manager, student_a):
    enable(api(manager), student_a)
    operator = api(ops)
    gateway.append({**gateway[0], "id": "wrong"})
    rows = operator.get(MEMBERS, secure=True).json()["members"]
    row = next(m for m in rows if m["id"] == student_a.pk)
    assert row["usage"] is None and row["quota"]["used"] is None and "reset_window" not in row
    gateway[1]["id"] = gateway[0]["id"]
    assert not operator.get(MEMBERS, secure=True).json()["available"]


def test_ops_changes_bind_the_displayed_group_revision_and_actor(api, gateway, ops, student_a, other_manager):
    operator = api(ops)
    batch = str(uuid4())
    body = {"revision": None, "quota": BUDGET, "batch": batch}
    foreign = target(other_manager)
    rows = operator.get(MEMBERS, secure=True).json()["members"]
    closed = next(r for r in rows if r["id"] == other_manager.pk)
    assert not closed["group_open"] and closed["quota"] is None
    assert operator.patch(foreign, body, format="json", secure=True).status_code == 404
    update_ai(groups=[str(student_a.group_id), str(other_manager.group_id)])
    wrong = f"{SERVICE}groups/{student_a.group_id}/members/{other_manager.pk}/"
    assert operator.patch(wrong, body, format="json", secure=True).status_code == 404
    for person in (student_a, other_manager):
        assert operator.patch(target(person), body, format="json", secure=True).data == {"synced": True}
    events = AdminEvent.objects.filter(action="budget", actor_id=ops.pk, outcome="applied")
    assert set(events.values_list("group_id", "target_id")) == {
        (student_a.group_id, student_a.pk), (other_manager.group_id, other_manager.pk)}
    assert len(set(events.values_list("batch", flat=True))) == 2
    assert operator.patch(foreign, body, format="json", secure=True).status_code == 409
    grant = CodexGrant.objects.get(member=other_manager)
    assert grant.changed_by == ops
    stop = {"revision": grant.changed_at.isoformat(), "enabled": False}
    ModuleSettings.objects.update(enabled=[])
    assert operator.patch(foreign, stop, format="json", secure=True).status_code == 404
    ModuleSettings.objects.update(enabled=["ai"])
    assert operator.patch(foreign, stop, format="json", secure=True).data == {"synced": True}
    grant.refresh_from_db()
    assert not grant.quota_amount and CodexGrant.objects.get(member=student_a).quota_amount > 0


def test_ops_reset_uses_the_live_window_once(api, ops, gateway, student_a, partially_used, monkeypatch):
    operator = api(ops)
    row = next(m for m in operator.get(MEMBERS, secure=True).json()["members"] if m["id"] == student_a.pk)
    data = {"window": row["reset_window"], "revision": row["revision"]}
    original, writes = magpie.request, []

    def send(action="", **fields):
        if action:
            writes.append((action, fields))
            stamp = timezone.now().isoformat()
            gateway[0]["limit"]["since"] = stamp
            gateway[0]["used"].update(start=stamp, cost=0)
        return original()

    monkeypatch.setattr(magpie, "request", send)
    path = target(student_a) + "reset/"
    assert operator.post(path, data, format="json", secure=True).data == {"synced": True}
    assert operator.post(path, data, format="json", secure=True).status_code == 409
    assert writes == [("reset-limit-key", {"key": gateway[0]["id"]})]
    assert AdminEvent.objects.filter(action="reset_budget", actor_id=ops.pk, group_id=student_a.group_id,
                                     target_id=student_a.pk, outcome="applied").count() == 1
