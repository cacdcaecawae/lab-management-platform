import asyncio
import json
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from django.contrib.auth import SESSION_KEY
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient
from websockets.asyncio.client import connect

from codex_access import relay
from codex_access.models import CodexGrant, DeviceTicket, Handoff
from codex_access.views import PerGroup, digest
from core import ai_service

from .site import setup_ai, update_ai

BASE = "/api/codex/handoffs/"
CLAIM = BASE + "claim/"


@pytest.fixture
def owner(group, student_a, api):
    setup_ai(group, handoff_groups=[str(group.pk)])
    return api(student_a)


def enroll(owner, secret, /, **changes):
    data = {"label": "办公室", "challenge": digest(secret), "owner": int(owner.session[SESSION_KEY])}
    return owner.post(BASE, {**data, **changes}, format="json", secure=True)


def claim(api, secret):
    return api().post(CLAIM, {}, format="json", secure=True, HTTP_AUTHORIZATION="Bearer " + secret)


def device(owner, api):
    secret = secrets.token_urlsafe(32)
    pending = enroll(owner, secret)
    assert pending.status_code == 201
    response = claim(api, secret)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    assert response.data["id"] == pending.data["id"]
    assert response.data["key"] != response.data["token"]
    path = BASE + str(response.data["id"]) + "/"
    return SimpleNamespace(path=path, secret=secret, **response.data)


def connect_data(owner, pc):
    response = owner.post(pc.path + "connect/", {}, format="json", secure=True)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    assert response.data["key"] == pc.key
    return response.data["ticket"]


def test_enrollment_binds_the_signed_in_member_and_expires(owner, student_a, api, settings):
    settings.DEBUG = False
    secret = secrets.token_urlsafe(32)
    strict = APIClient(enforce_csrf_checks=True)
    strict.force_login(student_a)
    assert enroll(strict, secret).status_code == 403
    assert owner.get(BASE).status_code == 403
    assert api().post(CLAIM, secure=True).status_code == 403
    assert api().post(CLAIM, HTTP_AUTHORIZATION="Bearer " + secret).status_code == 403
    assert claim(api, secret).status_code == 202
    for label in ["  ", "x" * 33, "bad\nname", 3]:
        assert enroll(owner, secret, label=label).status_code == 400
    assert enroll(owner, secret, challenge="123").status_code == 400
    assert enroll(owner, secret, owner=None).status_code == 400
    assert enroll(owner, secret, owner=0).status_code == 409
    assert enroll(owner, secret).status_code == 201
    assert enroll(owner, secret).status_code == 409
    assert owner.get(BASE, secure=True).data == []
    Handoff.objects.update(requested_at=timezone.now() - timedelta(seconds=121))
    assert claim(api, secret).status_code == 202
    pc = device(owner, api)
    assert Handoff.objects.count() == 1
    assert claim(api, pc.secret).status_code == 202
    assert enroll(owner, pc.secret).status_code == 409
    ticket = connect_data(owner, pc)
    storage = str(Handoff.objects.values().get()) + str(DeviceTicket.objects.values().get())
    for value in (pc.secret, pc.key, pc.token, ticket, owner.session.session_key):
        assert value not in storage


def test_no_late_first_connection_after_abandoning_local_confirmation(owner, api):
    pc = device(owner, api)
    Handoff.objects.update(requested_at=timezone.now() - timedelta(minutes=3))
    assert async_to_sync(relay.authorize)(pc.id, credential=digest(pc.token)) is None
    assert owner.get(BASE, secure=True).data == []


def test_multiple_devices_are_private_and_independent_of_the_model_gateway(
        owner, api, student_b, advisor, manager, other_advisor, ops):
    one, two = device(owner, api), device(owner, api)
    assert not CodexGrant.objects.exists()
    update_ai(admin_key="", pool="modified")
    assert owner.get(BASE, secure=True).data == []  # The assistant hasn't confirmed the account yet.
    last_seen = timezone.now() - timedelta(minutes=1)
    Handoff.objects.update(seen_at=last_seen)
    assert not owner.get(BASE, secure=True).data[0]["online"]
    assert len(owner.get(BASE, secure=True).data) == 2
    for who in (student_b, advisor, manager, other_advisor, ops):
        client = api(who)
        assert str(one.id) not in client.get(BASE, secure=True).content.decode()
        assert client.patch(one.path, {"label": "new"}, format="json", secure=True).status_code in (403, 404)
        assert client.post(one.path + "connect/", secure=True).status_code in (403, 404)
        assert client.delete(one.path, secure=True).status_code in (403, 404)
    assert owner.patch(one.path, {"label": " "}, format="json", secure=True).status_code == 400
    result = owner.patch(one.path, {"label": "实验室电脑"}, format="json", secure=True)
    assert result.data == {"id": one.id, "label": "实验室电脑", "seen_at": last_seen, "online": False}
    connect_data(owner, one)
    assert owner.delete(one.path, secure=True).status_code == 204
    assert not DeviceTicket.objects.exists()
    assert owner.post(one.path + "connect/", secure=True).status_code == 404
    assert [d["id"] for d in owner.get(BASE, secure=True).data] == [two.id]
    assert api().delete(CLAIM, secure=True, HTTP_AUTHORIZATION="Bearer " + one.token).status_code == 204
    assert Handoff.objects.count() == 1
    assert api().delete(CLAIM, secure=True, HTTP_AUTHORIZATION="Bearer " + two.token).status_code == 204
    assert not Handoff.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_revoking_while_another_browser_collects_a_ticket(owner, api):
    pc = device(owner, api)
    deleting = threading.Event()

    def mark_device_lock(execute, sql, params, many, context):
        if "codex_access_handoff" in sql and ("FOR UPDATE" in sql or sql.startswith("DELETE")):
            deleting.set()
        return execute(sql, params, many, context)

    def revoke():
        try:
            with connection.execute_wrapper(mark_device_lock):
                return owner.delete(pc.path, secure=True).status_code
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            row = Handoff.objects.select_for_update().get(pk=pc.id)
            DeviceTicket.objects.create(device=row, digest=secrets.token_hex(32), expires_at=timezone.now())
            pending = pool.submit(revoke)
            assert deleting.wait(5)
        assert pending.result(timeout=5) == 204
    assert not Handoff.objects.exists() and not DeviceTicket.objects.exists()


def test_gateway_changes_keep_devices_but_removing_their_group_revokes_them(owner, api):
    pc = device(owner, api)
    connect_data(owner, pc)
    previous = ai_service.current()
    for changes in ({"pool": "new"}, {"handoff_groups": []}):
        update_ai(**changes)
        service = ai_service.current()
        ai_service.service_changed.send(sender=None, previous=previous, service=service)
        assert Handoff.objects.exists() == DeviceTicket.objects.exists() == bool(service.handoff_groups)
        previous = service


def test_a_slow_disconnect_does_not_mark_the_new_connection_offline(owner, api):
    pc = device(owner, api)

    async def disconnect_after_reconnect():
        await Handoff.objects.filter(pk=pc.id).aupdate(seen_at=timezone.now() + timedelta(seconds=1))
        raise ConnectionAbortedError

    agent = AsyncMock()
    agent.recv.side_effect = disconnect_after_reconnect
    with pytest.raises(ConnectionAbortedError):
        async_to_sync(relay.Relay().computer)(agent, pc.id, digest(pc.token))
    assert Handoff.objects.get(pk=pc.id).online


def test_secret_bound_to_device_owner(owner, api):
    one, two = device(owner, api), device(owner, api)
    Handoff.objects.filter(pk=one.id).update(sealed_key=Handoff.objects.get(pk=two.id).sealed_key)
    assert owner.post(one.path + "connect/", secure=True).status_code == 409


def test_disabling_after_permission_check_prevents_new_enrollment(owner, api, ops, monkeypatch):
    initial = PerGroup.initial

    def pause(view, *args, **kwargs):
        initial(view, *args, **kwargs)
        assert api(ops).put("/api/system/modules/", {"revision": 0, "enabled": []}, format="json").status_code == 200

    monkeypatch.setattr(PerGroup, "initial", pause)
    response = enroll(owner, secrets.token_urlsafe(32))
    assert response.status_code == 404 and not Handoff.objects.exists()


@pytest.mark.parametrize("reason", ["disabled", "feature", "password", "ban", "group"])
def test_credentials_end_when_authority_changes(owner, api, student_a, other_group, ops, reason):
    pc = device(owner, api)
    secret = secrets.token_urlsafe(32)
    assert enroll(owner, secret).status_code == 201
    if reason == "disabled":
        update_ai(handoff_groups=[])
    elif reason == "feature":
        assert api(ops).put("/api/system/modules/", {"revision": 0, "enabled": ["codex"]},
                            format="json").status_code == 200
    else:
        if reason == "group":
            student_a.group = other_group
        elif reason == "ban":
            student_a.is_active = False
        else:
            student_a.must_change_password = True
        student_a.save()
    if reason != "disabled":
        assert not Handoff.objects.exists()
    assert claim(api, secret).status_code == 202
    if reason == "disabled":
        with pytest.raises(PermissionError):
            async_to_sync(relay.authorize)(pc.id, credential=digest(pc.token))
    else:
        assert async_to_sync(relay.authorize)(pc.id, credential=digest(pc.token)) is None
    assert owner.get(BASE, secure=True).status_code in (403, 404)


def test_tickets_are_single_use_session_scoped_and_short_lived(owner, api, student_a):
    pc, other = device(owner, api), device(owner, api)
    session = owner.session.session_key
    new_session = api(student_a).session.session_key
    check = async_to_sync(relay.authorize)
    ticket = connect_data(owner, pc)
    assert check(other.id, [session], ticket=ticket) is None
    assert check(pc.id, [new_session], ticket=ticket) is None
    assert check(pc.id, [session], ticket=ticket) == {session}
    assert check(pc.id, [session], ticket=ticket) is None
    ticket = connect_data(owner, pc)
    DeviceTicket.objects.update(expires_at=timezone.now())
    assert check(pc.id, [session], ticket=ticket) is None
    owner.logout()
    assert check(pc.id, [session]) == set()


@pytest.fixture
def loopback(owner, api, settings):
    settings.ALLOWED_HOSTS = [*settings.ALLOWED_HOSTS, "127.0.0.1"]
    settings.DEBUG = False
    pc = device(owner, api)
    cookie = f"{settings.SESSION_COOKIE_NAME}={owner.session.session_key}"

    @asynccontextmanager
    async def run():
        async with relay.server("127.0.0.1", 0) as server:
            host = f"127.0.0.1:{server.sockets[0].getsockname()[1]}"

            def open_socket(cookie=None, origin=None, scheme="https", device=pc):
                url = f"ws://{host}/ws/codex/{device.id}/"
                headers = {"X-Forwarded-Proto": scheme}
                if cookie:
                    headers["Cookie"] = cookie
                    origin = origin or "https://" + host
                return connect(url, proxy=None, additional_headers=headers, origin=origin)

            yield open_socket

    return pc, cookie, run


async def closed(ws, code):
    await asyncio.wait_for(ws.wait_closed(), 3)
    assert ws.close_code == code


async def receive(ws):
    return json.loads(await asyncio.wait_for(ws.recv(), 3))


async def subscribe(ws, ticket):
    await ws.send(json.dumps({"ticket": ticket}))
    ready = await receive(ws)
    assert ready == {"ready": True, "viewer": ready["viewer"]}
    assert len(ready["viewer"]) == 22
    return ready["viewer"]


async def send_to(agent, viewer, size=160):
    snapshot = {"snapshot": secrets.token_urlsafe(size)}
    await agent.send(json.dumps({"viewer": viewer, **snapshot}))
    return snapshot


async def identify(agent, pc):
    await agent.send(json.dumps({"desktop": pc.token}))
    assert await receive(agent) == {"ready": True}


def test_relay_handshake_and_frame_limits(owner, loopback, monkeypatch):
    pc, desktop_cookie, run = loopback
    offline, primary, duplicate, extra = [connect_data(owner, pc) for _ in range(4)]

    async def exercise():
        async with run() as open_socket:
            async with open_socket(desktop_cookie, "https://outside.invalid") as wrong:
                await closed(wrong, 1008)
            async with open_socket(scheme="http") as wrong:
                await closed(wrong, 1008)
            with monkeypatch.context() as patch:
                patch.setattr(relay, "AUTH_TIMEOUT", 0.1)
                async with open_socket() as late:
                    await closed(late, 1013)
            async with open_socket() as legacy:
                await legacy.send(json.dumps({"token": pc.token}))
                await closed(legacy, 1008)
            snapshot = secrets.token_urlsafe(160)
            for frame in ["bad-json", json.dumps({"snapshot": snapshot}),
                          json.dumps({"snapshot": snapshot, "viewer": "A" * 21 + "+"})]:
                async with open_socket() as malformed:
                    await identify(malformed, pc)
                    await malformed.send(frame)
                    await closed(malformed, 1008)
            async with open_socket() as wrong:
                await wrong.send(json.dumps({"desktop": pc.secret}))
                await closed(wrong, 4403)
            async with open_socket(desktop_cookie) as absent:
                await absent.send(json.dumps({"ticket": offline}))
                await closed(absent, 4404)

            async with open_socket() as agent, open_socket(desktop_cookie) as desktop:
                await identify(agent, pc)
                first = await subscribe(desktop, primary)
                command = {"command": secrets.token_urlsafe(65)}
                async with open_socket(desktop_cookie) as impersonator:
                    tab = await subscribe(impersonator, duplicate)
                    assert tab != first
                    await impersonator.send(json.dumps({"viewer": first, **command}))
                    await closed(impersonator, 1008)
                    assert await receive(agent) == {"left": tab}
                async with open_socket(desktop_cookie) as oversized:
                    oversized_id = await subscribe(oversized, extra)
                    await oversized.send(json.dumps({"command": "A" * (12 * 1024 + 4)}))
                    await closed(oversized, 1008)
                    assert await receive(agent) == {"left": oversized_id}
                large = await send_to(agent, first, size=73000)
                assert await receive(desktop) == large
                await send_to(agent, first, size=74000)
                await closed(agent, 1009)
                await closed(desktop, 4404)

    async_to_sync(exercise)()


def test_loopback_private_live_relay(owner, student_a, api, settings, loopback, monkeypatch):
    pc, desktop_cookie, run = loopback
    phone = api(student_a)
    phone_cookie = f"{settings.SESSION_COOKIE_NAME}={phone.session.session_key}"
    primary = connect_data(owner, pc)
    second = connect_data(phone, pc)

    async def exercise():
        async with run() as open_socket:
            async with open_socket() as agent, open_socket(desktop_cookie) as desktop:
                await identify(agent, pc)
                first = await subscribe(desktop, primary)
                assert (await sync_to_async(owner.get)(BASE, secure=True)).data[0]["online"]
                async with open_socket(desktop_cookie) as replay:
                    await replay.send(json.dumps({"ticket": primary}))
                    await closed(replay, 4403)
                snapshot = await send_to(agent, first)
                assert await receive(desktop) == snapshot
                # A phone connects after the relay started checking this update's viewers.
                checking, resume = asyncio.Event(), asyncio.Event()
                original = relay.authorize

                async def delay_agent(*args, **kwargs):
                    valid = await original(*args, **kwargs)
                    if kwargs.get("credential") and not checking.is_set():
                        checking.set()
                        await asyncio.wait_for(resume.wait(), 3)
                    return valid

                monkeypatch.setattr(relay, "authorize", delay_agent)
                final = await send_to(agent, first)
                await asyncio.wait_for(checking.wait(), 3)
                async with open_socket(phone_cookie) as mobile:
                    phone_id = await subscribe(mobile, second)
                    assert phone_id != first
                    resume.set()
                    assert await receive(desktop) == final
                    command = {"command": secrets.token_urlsafe(65)}
                    await mobile.send(json.dumps(command))
                    assert await receive(agent) == {"viewer": phone_id, **command}
                    # No cached or broadcast snapshot may arrive before the phone's own reply.
                    mobile_view = await send_to(agent, phone_id)
                    assert await receive(mobile) == mobile_view
                    await sync_to_async(phone.logout)()
                    await mobile.send(json.dumps(command))
                    await closed(mobile, 4403)
                    assert await receive(agent) == {"left": phone_id}
                await send_to(agent, phone_id)
                valid = await send_to(agent, first)
                assert await receive(desktop) == valid
                fresh = {"command": secrets.token_urlsafe(54)}
                await desktop.send(json.dumps(fresh))
                assert await receive(agent) == {"viewer": first, **fresh}
                await agent.close()
                await closed(desktop, 4404)

    async_to_sync(exercise)()


def test_relay_drops_delayed_replies_from_other_devices_and_closed_tabs(owner, api, loopback):
    pc, desktop_cookie, run = loopback
    other = device(owner, api)
    primary, later = connect_data(owner, pc), connect_data(owner, pc)
    other_ticket = connect_data(owner, other)

    async def exercise():
        async with run() as open_socket, open_socket() as agent:
            await identify(agent, pc)
            async with open_socket(desktop_cookie) as desktop:
                first = await subscribe(desktop, primary)
                async with open_socket(device=other) as laptop, open_socket(desktop_cookie, device=other) as office:
                    await identify(laptop, other)
                    office_id = await subscribe(office, other_ticket)
                    await send_to(laptop, first)
                    valid = await send_to(laptop, office_id)
                    assert await receive(office) == valid
                local = await send_to(agent, first)
                assert await receive(desktop) == local
            assert await receive(agent) == {"left": first}
            async with open_socket(desktop_cookie) as desktop:
                current = await subscribe(desktop, later)
                assert current != first
                await send_to(agent, first)
                new = await send_to(agent, current)
                assert await receive(desktop) == new
                assert (await sync_to_async(owner.delete)(pc.path, secure=True)).status_code == 204
                await send_to(agent, current)
                await closed(desktop, 4403)
                await closed(agent, 4403)

    async_to_sync(exercise)()


def test_idle_viewer_loses_access_on_logout(owner, loopback, monkeypatch):
    pc, desktop_cookie, run = loopback
    ticket = connect_data(owner, pc)

    async def exercise():
        async with run() as open_socket, open_socket() as agent, open_socket(desktop_cookie) as desktop:
            monkeypatch.setattr(relay, "HEARTBEAT", 0.2)
            await identify(agent, pc)
            first = await subscribe(desktop, ticket)
            await sync_to_async(owner.logout)()
            await closed(desktop, 4403)
            assert await receive(agent) == {"left": first}

    async_to_sync(exercise)()
