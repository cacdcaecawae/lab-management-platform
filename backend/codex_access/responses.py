"""Responses WebSockets use the member's current grant, independently of device pairing."""
import asyncio
import logging
import secrets

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import DatabaseError, connection
from django.http.request import split_domain_port, validate_host
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import WebSocketException

from core import ai_service, modules

from . import magpie
from .views import authorized

UPSTREAM = ai_service.LOCAL.replace("http://", "ws://") + "/responses"
LIMIT = 32 * 1024 * 1024  # Same as nginx.codex.inc. Never increase the device relay's limit.
IDLE = 600
LOG = logging.getLogger(__name__)
LOG.setLevel(logging.WARNING)


class GatewayConnection(connect):
    # This private endpoint is the only destination allowed to receive the request and key.
    def process_redirect(self, exc):
        return exc


@sync_to_async(thread_sensitive=False)
@ai_service.middleware
def access(authorization):
    """A fresh site snapshot per message. No database connection is held while the model runs."""
    try:
        service = ai_service.current()
        if service.url != ai_service.LOCAL or not magpie.configured():
            return 404, ""
        if authorization is None:  # Anonymous capability check, no model or gateway request.
            selected = modules.selection()
            if not service.groups or (selected is not None and "codex" not in selected):
                return 404, ""
            return 204, ""
        grant = authorized(authorization)
        if not grant:
            return 401, ""
        if not magpie.pool_allows(grant):
            return 403, ""
        return 200, magpie.internal_key(grant)
    except (DatabaseError, magpie.Unavailable):
        return 503, ""
    finally:
        connection.close()


async def handshake(client, request):
    headers = request.headers
    try:
        domain, _ = split_domain_port(headers.get("Host", "").lower())
        if (not domain or not validate_host(domain, settings.ALLOWED_HOSTS) or headers.get("X-Forwarded-Proto") != "https"
                or request.path != "/codex/v1/responses" or "Origin" in headers or "Cookie" in headers):
            return client.respond(403, "")
        if headers.get("Upgrade", "").lower() != "websocket":
            if headers.get("X-Phase-Probe") != "responses-v1":
                return client.respond(405, "")
            status, _ = await access(None)
            reply = client.respond(status, "")
            reply.headers["Cache-Control"] = "no-store"
            if status == 204:
                reply.headers["X-Phase-Transport"] = "responses-v1"
            return reply
        client.authorization = headers.get("Authorization", "")
    except LookupError:  # Repeated headers are ambiguous (MultipleValuesError is not a KeyError).
        return client.respond(400, "")
    status, client.gateway_key = await access(client.authorization)
    if status != 200:
        # Only 426 makes Codex use HTTP for the rest of its session. It retries other refusals every few minutes.
        return client.respond(426 if status == 404 else status, "")


async def forward(client, gateway, idle):
    async for frame in client:
        idle.reschedule(asyncio.get_running_loop().time() + IDLE)
        if not isinstance(frame, str):
            await client.close(1003)
            return
        # Rotating a personal key doesn't rotate the underlying gateway key shared with web chat.
        status, key = await access(client.authorization)
        if status != 200 or not secrets.compare_digest(key, client.gateway_key):
            await client.close(1008)
            return
        await gateway.send(frame)
        del frame


async def stream(client, gateway, idle):
    async for frame in gateway:
        idle.reschedule(asyncio.get_running_loop().time() + IDLE)
        await client.send(frame)


async def relay(client):
    headers = {"Authorization": "Bearer " + client.gateway_key}
    try:
        async with (
            GatewayConnection(UPSTREAM, additional_headers=headers, proxy=None, compression=None,
                              max_size=LIMIT, max_queue=1, open_timeout=5, close_timeout=2, logger=LOG) as gateway,
            asyncio.timeout(IDLE) as idle,
        ):
            tasks = [asyncio.create_task(fn(client, gateway, idle)) for fn in (forward, stream)]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    except (OSError, WebSocketException):
        await client.close(1011)


def server(host, port):
    # A pong waits behind the message being uploaded, which can take minutes. IDLE ends dead connections.
    return serve(relay, host, port, process_request=handshake, max_size=LIMIT, max_queue=1, compression=None,
                 open_timeout=8, ping_timeout=None, close_timeout=2, server_header=None, logger=LOG)
