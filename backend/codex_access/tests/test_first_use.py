"""First-time personal budget recovery. No HTTP request reaches a real gateway."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from django.db import connections

from codex_access import magpie, shared
from codex_access.magpie import request as gateway_request
from codex_access.models import CodexGrant
from core import ai_gateway
from core.models import AdminEvent

from .test_access import BASE, gateway, issue, save_quota
from .test_shared import MODEL, SERVICE, requests, restore_grants, send, site


@pytest.fixture
def interrupted(site, gateway, monkeypatch):
    original = magpie.request
    monkeypatch.setattr(magpie, "catalog", lambda key: [{"id": MODEL}])

    def fail(step, exc=magpie.Unavailable):
        attempts = []

        def request(action="", **fields):
            if action == step:
                attempts.append(fields)
                if len(attempts) == 1:
                    raise exc()
            return original(action, **fields)

        monkeypatch.setattr(magpie, "request", request)
        return attempts, lambda: original(step, **attempts[0])

    return fail


def holds(client):
    response = client.get(SERVICE + "first-use/", secure=True)
    assert response.status_code == 200 and response["Cache-Control"] == "private, no-store"
    return response.data


def confirm(client, row, **fields):
    data = {"confirmed": True, "revision": row["revision"], **fields}
    return client.post(f"{SERVICE}first-use/{row['id']}/", data, format="json", secure=True)


@pytest.mark.parametrize("step", ["add-key", "limit-key", "mcp-key", "accounts-key", "access-key", "rotate-key"])
def test_retry_only_when_no_request_was_sent(step, interrupted, api, student_a, ops, gateway, requests):
    attempts, _ = interrupted(step, magpie.NotSent)
    member = api(student_a)
    assert member.post("/api/ai/catalog/").status_code == 503
    assert not holds(api(ops)) and not requests
    assert issue(member).status_code == 201 and send(member) == 200
    assert len(attempts) == 2 and len(gateway) == 1
    assert gateway[0]["limit"] == {"period": "month", "cost": 10}
    assert not CodexGrant.objects.get().first_use


@pytest.mark.parametrize("step", ["add-key", "limit-key"])
def test_late_first_write_is_read_back_without_repeating_it(step, interrupted, api, student_a, ops, gateway, requests):
    attempts, arrive = interrupted(step)
    member = api(student_a)
    assert issue(member).status_code == 503
    hold, = holds(api(ops))
    assert member.get("/api/ai/overview/").data["first_use"] == "retry"
    assert member.get(BASE + "overview/", secure=True).data["members"][0]["first_use"] == "retry"
    assert member.post("/api/ai/catalog/", {"existing_only": True}, format="json").data == []
    assert issue(member).status_code == 409 and not requests
    arrive()
    assert member.post("/api/ai/catalog/").status_code == 200
    assert issue(member).status_code == 201 and send(member) == 200
    assert len(attempts) == len(gateway) == 1
    assert not holds(api(ops)) and confirm(api(ops), hold).status_code == 404


@pytest.mark.parametrize(("step", "stage"), [("add-key", "create"), ("limit-key", "limit"), ("rotate-key", "key")])
def test_ops_confirms_only_one_unresolved_default(
    step, stage, interrupted, api, student_a, student_b, ops, manager, gateway, requests,
):
    member, operator = api(student_a), api(ops)
    for student in (student_a, student_b):
        interrupted(step)
        assert send(api(student)) == 503
    first, other = holds(operator)
    assert first["stage"] == stage and first["label"] == CodexGrant.objects.get(member=student_a).label
    assert api(manager).get(SERVICE + "first-use/", secure=True).status_code == 403
    assert operator.get(SERVICE + "first-use/").status_code == 403
    assert confirm(member, first).status_code == confirm(api(manager), first).status_code == 403
    assert confirm(operator, first, confirmed=False).status_code == 400
    assert confirm(operator, first, revision="stale").status_code == 409
    assert confirm(operator, first).status_code == 200
    assert holds(operator) == [other] and not requests
    assert confirm(operator, first).status_code == 404
    assert issue(member).status_code == 201 and send(member) == 200
    assert holds(operator) == [other]
    assert sum(k["name"] == first["label"] for k in gateway) == 1
    event = AdminEvent.objects.get(action="first_use")
    assert (event.actor_id, event.target_id, event.outcome) == (ops.pk, student_a.pk, "applied")


def test_ambiguous_caller_is_never_adopted(interrupted, api, student_a, gateway, ops):
    attempts, arrive = interrupted("add-key")
    member, operator = api(student_a), api(ops)
    assert issue(member).status_code == 503
    first, = holds(operator)
    arrive()
    gateway[0]["readOnly"] = False
    assert confirm(operator, first).status_code == 409
    gateway[0]["readOnly"] = True
    arrive()
    assert issue(member).status_code == confirm(operator, first).status_code == 503
    assert holds(operator) == [first] and len(attempts) == 1
    assert all(k["readOnly"] and "limit" not in k for k in gateway)


@pytest.mark.parametrize("edit", [{"readOnly": False}, {"off": True}, {"limit": {"period": "week", "cost": 3}}])
def test_immediate_readback_cannot_override_a_modified_caller(edit, site, gateway, api, student_a, ops, monkeypatch):
    original, writes = magpie.request, []

    def lost(action="", **fields):
        if action:
            writes.append(action)
        result = original(action, **fields)
        if action == "add-key":
            gateway[0].update(edit)
            raise magpie.Unavailable()
        return result

    monkeypatch.setattr(magpie, "request", lost)
    assert issue(api(student_a)).status_code == 503
    assert issue(api(student_a)).status_code == 409
    assert confirm(api(ops), holds(api(ops))[0]).status_code == 409
    assert writes == ["add-key"] and not CodexGrant.objects.get().caller


def test_failed_read_after_rotation_never_repeats_rotation(site, api, student_a, monkeypatch, ops):
    original, writes = magpie.request, []

    def no_network(*args):
        raise ai_gateway.NotSent

    def check_after_rotation(action="", **fields):
        if action == "models":
            return gateway_request(action)
        result = original(action, **fields)
        if action == "rotate-key":
            writes.append(action)
            result["accountNames"]["unknown/one"] = "new"
        return result

    monkeypatch.setattr(ai_gateway, "exchange", no_network)
    monkeypatch.setattr(magpie, "request", check_after_rotation)
    assert issue(api(student_a)).status_code == 503
    assert issue(api(student_a)).status_code == 409
    assert writes == ["rotate-key"] and holds(api(ops))[0]["stage"] == "key"


@pytest.mark.django_db(transaction=True)
def test_resume_serializes_with_other_channel_and_pause(interrupted, api, student_a, manager, gateway, monkeypatch):
    attempts, arrive = interrupted("add-key")
    assert issue(api(student_a)).status_code == 503
    arrive()
    waiting, resume, sync = Event(), Event(), shared.sync_limit

    def delay(grant):
        waiting.set()
        assert resume.wait(10)
        return sync(grant)

    def retry():
        try:
            return issue(api(student_a)).status_code
        finally:
            connections.close_all()

    monkeypatch.setattr(shared, "sync_limit", delay)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(retry)
        try:
            assert waiting.wait(10)
            assert api(student_a).post("/api/ai/catalog/").status_code == 403
            assert save_quota(api(manager), student_a, None).status_code == 200
        finally:
            resume.set()
        assert result.result(timeout=10) == 503
    assert issue(api(student_a)).status_code == 403 and len(attempts) == len(gateway) == 1
    assert gateway[0]["readOnly"] and "limit" not in gateway[0]


def test_pause_and_restore_never_restart_default(interrupted, api, student_a, ops, manager, monkeypatch):
    _, arrive = interrupted("limit-key")
    member, operator = api(student_a), api(ops)
    assert issue(member).status_code == 503
    first, = holds(operator)
    arrive()
    with monkeypatch.context() as blocked:
        blocked.setattr(shared, "restore_pending", lambda: True)
        assert not holds(operator) and confirm(operator, first).status_code == 409
        assert issue(member).status_code == 409
    assert save_quota(api(manager), student_a, None).status_code == 200
    assert not holds(operator) and confirm(operator, first).status_code == 404
    assert issue(member).status_code == 403


def test_manual_ten_dollars_has_no_auto_recovery(interrupted, api, ops, manager):
    _, arrive = interrupted("limit-key")
    teacher = api(manager)
    assert not save_quota(teacher, manager, {"period": "month", "amount": 10}).data["synced"]
    arrive()
    assert not holds(api(ops)) and issue(teacher).status_code == 409


@pytest.mark.parametrize("change", ["restore", "pool", "member"])
def test_old_first_use_can_never_resume_after_an_authorization_change(change, interrupted, site, api, student_a, ops):
    attempts, arrive = interrupted("add-key")
    member, operator = api(student_a), api(ops)
    assert issue(member).status_code == 503
    first, = holds(operator)
    arrive()
    if change == "restore":
        restore_grants()
    elif change == "pool":
        updated = {**site, "pool": "New", "revision": 1}
        assert operator.put(SERVICE, updated, format="json", secure=True).status_code == 200
    else:
        for active in (False, True):
            student_a.is_active = active
            student_a.save(update_fields=["is_active"])
    assert not holds(operator) and confirm(operator, first).status_code == 404
    assert issue(member).status_code == 409 and len(attempts) == 1
    assert not CodexGrant.objects.get().first_use


def test_only_connection_failure_is_known_not_to_have_sent(monkeypatch):
    class Unreachable:
        def __init__(self, *args, **kwargs):
            pass

        def connect(self):
            raise TimeoutError

        def close(self):
            pass

    monkeypatch.setattr(ai_gateway, "HTTPConnection", Unreachable)
    with pytest.raises(ai_gateway.NotSent), ai_gateway.exchange("http://test.invalid", b"{}", "application/json"):
        pytest.fail("connection unexpectedly opened")

    class Sent(Unreachable):
        def connect(self):
            self.sock = object()

        def request(self, *args):
            raise TimeoutError

    monkeypatch.setattr(ai_gateway, "HTTPConnection", Sent)
    with pytest.raises(TimeoutError), ai_gateway.exchange("http://test.invalid", b"{}", "application/json"):
        pytest.fail("unexpected response")
