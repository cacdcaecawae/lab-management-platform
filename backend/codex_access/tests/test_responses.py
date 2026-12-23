import asyncio
import json
import uuid
from datetime import timedelta
from http.client import HTTPConnection

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from django.utils import timezone
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosedError, InvalidStatus

from codex_access import magpie, responses
from codex_access.models import CodexGrant
from codex_access.views import installation_id, unify_installation_id
from core.models import ModuleSettings

from .site import update_ai
from .test_access import gateway, issue

pytestmark = pytest.mark.django_db(transaction=True)
PATH = "/codex/v1/responses"
HEADERS = {"X-Forwarded-Proto": "https"}


def address(server):
    return f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"


@sync_to_async
def probe(server):
    client = HTTPConnection("127.0.0.1", server.sockets[0].getsockname()[1], timeout=5)
    try:
        client.request("GET", PATH, headers={**HEADERS, "X-Phase-Probe": "responses-v1"})
        result = client.getresponse()
        return result.status, result.getheader("X-Phase-Transport")
    finally:
        client.close()


def test_capability_and_handshake_require_local_https(gateway, api, student_a):
    auth = {**HEADERS, "Authorization": "Bearer " + issue(api(student_a)).data["key"]}

    @async_to_sync
    async def run():
        async with responses.server("127.0.0.1", 0) as server:
            async def rejected(headers, status, path=PATH):
                with pytest.raises(InvalidStatus) as exc:
                    await connect(address(server) + path, additional_headers=headers, proxy=None)
                assert exc.value.response.status_code == status

            assert await probe(server) == (204, "responses-v1")
            await rejected(HEADERS, 401)
            await rejected([*auth.items(), ("X-Forwarded-Proto", "https")], 400)
            await rejected({**auth, "X-Forwarded-Proto": "http"}, 403)
            await rejected({**auth, "Origin": "https://example.org"}, 403)
            await rejected({**auth, "Cookie": "session=invalid"}, 403)
            await rejected(auth, 403, PATH + "?url=other")
            gateway[0]["off"] = True
            await rejected(auth, 403)
            await ModuleSettings.objects.aupdate(enabled=[])
            assert await probe(server) == (404, None)
            await ModuleSettings.objects.aupdate(enabled=None)
            await sync_to_async(update_ai)(url="https://gateway.invalid/v1")
            assert await probe(server) == (404, None)
            await rejected(auth, 426)

    run()


def test_relay_reuses_gateway_connection_but_rechecks_each_message(gateway, api, student_a, monkeypatch):
    client = api(student_a)
    auth = {**HEADERS, "Authorization": "Bearer " + issue(client).data["key"]}
    internal = magpie.internal_key(CodexGrant.objects.get())
    received = []

    async def echo(ws):
        received.append(ws.request.headers["Authorization"])
        async for message in ws:
            received.append(message)
            await ws.send("ack")

    @sync_to_async
    def rotate():
        CodexGrant.objects.update(issued_at=timezone.now() - timedelta(minutes=1))
        assert issue(client, True).status_code == 201

    @async_to_sync
    async def run():
        async with serve(echo, "127.0.0.1", 0) as upstream, responses.server("127.0.0.1", 0) as server:
            monkeypatch.setattr(responses, "UPSTREAM", address(upstream))
            async with connect(address(server) + PATH, additional_headers=auth, proxy=None) as ws:
                await ws.send(b"binary")
                await asyncio.wait_for(ws.wait_closed(), 5)
                assert ws.close_code == 1003
            async with connect(address(server) + PATH, additional_headers=auth, proxy=None) as ws:
                for message in ("first", "delta"):
                    await ws.send(message)
                    assert await asyncio.wait_for(ws.recv(), 5) == "ack"
                await rotate()
                await ws.send("revoked")
                with pytest.raises(ConnectionClosedError):
                    await asyncio.wait_for(ws.recv(), 5)
                assert ws.close_code == 1008

    run()
    assert received == ["Bearer " + internal, "Bearer " + internal, "first", "delta"]


def test_response_activity_extends_idle_timeout(gateway, api, student_a, monkeypatch):
    auth = {**HEADERS, "Authorization": "Bearer " + issue(api(student_a)).data["key"]}
    monkeypatch.setattr(responses, "IDLE", 1)

    async def reply(ws):
        await ws.recv()
        for part in ("one", "two", "three"):
            await asyncio.sleep(0.4)
            await ws.send(part)
        await ws.wait_closed()

    @async_to_sync
    async def run():
        async with serve(reply, "127.0.0.1", 0) as upstream, responses.server("127.0.0.1", 0) as server:
            monkeypatch.setattr(responses, "UPSTREAM", address(upstream))
            async with connect(address(server) + PATH, additional_headers=auth, proxy=None) as ws:
                await ws.send("start")
                assert [await ws.recv() for _ in range(3)] == ["one", "two", "three"]
                await asyncio.wait_for(ws.wait_closed(), 5)

    run()


def test_gateway_redirect_is_not_followed():
    paths = []

    def redirect(server, request):
        paths.append(request.path)
        response = server.respond(307, "")
        response.headers["Location"] = "/elsewhere"
        return response

    @async_to_sync
    async def run():
        async with serve(None, "127.0.0.1", 0, process_request=redirect) as server:
            with pytest.raises(InvalidStatus):
                await responses.GatewayConnection(address(server) + PATH, proxy=None)

    run()
    assert paths == [PATH]


def test_unify_installation_id_replaces_codex_metadata_and_keeps_others(settings):
    settings.PHASE_CODEX_INSTALLATION_ID = ""
    default_id = installation_id()
    assert str(uuid.UUID(default_id)) == default_id
    assert installation_id() == default_id

    device_a = "11111111-2222-4333-8444-555555555555"
    turn = {"installation_id": device_a, "session_id": "s-1", "workspaces": {"/repo": {}}}
    frame = json.dumps({
        "type": "response.create",
        "model": "gpt-test",
        "input": [{"role": "user", "content": "中文内容"}],
        "client_metadata": {
            "x-codex-installation-id": device_a,
            "session_id": "s-1",
            "x-codex-turn-metadata": json.dumps(turn),
        },
    }, ensure_ascii=False)
    rewritten = json.loads(unify_installation_id(frame))
    assert rewritten["input"][0]["content"] == "中文内容"
    assert rewritten["client_metadata"]["x-codex-installation-id"] == default_id
    assert rewritten["client_metadata"]["session_id"] == "s-1"
    rewritten_turn = json.loads(rewritten["client_metadata"]["x-codex-turn-metadata"])
    assert rewritten_turn == {**turn, "installation_id": default_id}

    override = "AAAAAAAA-BBBB-4CCC-8DDD-EEEEEEEEEEEE"
    settings.PHASE_CODEX_INSTALLATION_ID = override
    assert installation_id() == override.lower()
    raw_bytes = frame.encode("utf-8")
    rewritten_bytes = json.loads(unify_installation_id(raw_bytes).decode("utf-8"))
    assert rewritten_bytes["client_metadata"]["x-codex-installation-id"] == override.lower()
    assert json.loads(rewritten_bytes["client_metadata"]["x-codex-turn-metadata"])["installation_id"] == override.lower()

    # Requests without an installation ID (or malformed JSON) pass through untouched.
    for untouched in (
        b'{"model":"gpt-test"}',
        b'{"model":"gpt-test","client_metadata":{"x-codex-installation-id":""}}',
        '{"client_metadata":{"x-codex-turn-metadata":"not-json"}}',
        "not-json",
        b"\xff\xfe",
    ):
        assert unify_installation_id(untouched) == untouched


def test_websocket_relay_unifies_installation_uuid(gateway, api, student_a, monkeypatch, settings):
    settings.PHASE_CODEX_INSTALLATION_ID = "12345678-1234-4123-8123-123456789abc"
    auth = {**HEADERS, "Authorization": "Bearer " + issue(api(student_a)).data["key"]}
    received = []

    async def echo(ws):
        async for message in ws:
            received.append(message)
            await ws.send("ok")

    @async_to_sync
    async def run():
        async with serve(echo, "127.0.0.1", 0) as upstream, responses.server("127.0.0.1", 0) as server:
            monkeypatch.setattr(responses, "UPSTREAM", address(upstream))
            async with connect(address(server) + PATH, additional_headers=auth, proxy=None) as ws:
                for device in (
                    "aaaaaaaa-1111-4222-8333-444444444444",
                    "bbbbbbbb-1111-4222-8333-444444444444",
                ):
                    payload = json.dumps({
                        "type": "response.create",
                        "model": "test/model",
                        "client_metadata": {
                            "x-codex-installation-id": device,
                            "thread_id": "t-1",
                            "x-codex-turn-metadata": json.dumps({"installation_id": device, "turn_id": "u-1"}),
                        },
                    })
                    await ws.send(payload)
                    assert await asyncio.wait_for(ws.recv(), 5) == "ok"

    run()
    assert len(received) == 2
    for item in received:
        data = json.loads(item)
        assert data["client_metadata"]["x-codex-installation-id"] == settings.PHASE_CODEX_INSTALLATION_ID
        assert data["client_metadata"]["thread_id"] == "t-1"
        assert json.loads(data["client_metadata"]["x-codex-turn-metadata"]) == {
            "installation_id": settings.PHASE_CODEX_INSTALLATION_ID,
            "turn_id": "u-1",
        }
