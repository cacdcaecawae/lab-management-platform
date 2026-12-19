"""Single-process relay behind Phase's HTTPS proxy. Only opaque messages cross it."""
import asyncio
import json
import logging
import re
import secrets
import time

from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib.auth import HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.models import Session
from django.db import DatabaseError, connection
from django.http import parse_cookie
from django.http.request import split_domain_port, validate_host
from django.utils import timezone
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from .handoff import CLAIM_WINDOW, HEARTBEAT, eligible, ticket_digest
from .models import DeviceTicket, Handoff
from .views import digest

FRAME = 96 * 1024
AUTH_TIMEOUT = 5
DENIED, OFFLINE = 4403, 4404
READY = '{"ready":true}'


def handshake(request):
    path = re.fullmatch(r"/ws/codex/([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})/", request.path)
    headers = request.headers
    host = headers["Host"].lower()
    scheme = headers.get("X-Forwarded-Proto", "http")
    domain, _ = split_domain_port(host)
    if not path or not domain or not validate_host(domain, settings.ALLOWED_HOSTS):
        raise ValueError
    if scheme != "https" and not (settings.DEBUG and scheme == "http"):
        raise ValueError
    origin = headers.get("Origin")
    if origin is None and "Cookie" not in headers:
        return path[1], None
    if origin != f"{scheme}://{host}":
        raise ValueError
    session = parse_cookie(headers["Cookie"])[settings.SESSION_COOKIE_NAME]
    if not re.fullmatch(r"[a-z0-9]{32}", session):
        raise ValueError
    return path[1], session


def message(frame, name, minimum, maximum):
    if not isinstance(frame, str) or len(frame) > min(FRAME, maximum + 64):
        raise ValueError
    data = json.loads(frame)
    fields = {name, "viewer"} if name == "snapshot" else {name}
    if not isinstance(data, dict) or data.keys() != fields or not isinstance(data[name], str):
        raise ValueError
    if "viewer" in data:
        viewer = data["viewer"]
        if not isinstance(viewer, str) or not re.fullmatch(r"[-_a-zA-Z0-9]{22}", viewer):
            raise ValueError
    value = data[name]
    if not minimum <= len(value) <= maximum or len(value) % 4 == 1 or not re.fullmatch(r"[-_a-zA-Z0-9]+", value):
        raise ValueError
    return data


@sync_to_async
def authorize(pk, sessions=(), *, credential=None, ticket=None, heartbeat=None):
    """Authorize all viewers with one session query, including on every forwarded action."""
    try:
        row = Handoff.objects.select_related("member").filter(pk=pk, credential__isnull=False).first()
        if not row or (credential and not secrets.compare_digest(row.credential, credential)):
            return None
        if not row.seen_at and row.requested_at <= timezone.now() - CLAIM_WINDOW:
            return None
        if not eligible(row):
            raise PermissionError
        now = timezone.now()
        if heartbeat:
            Handoff.objects.filter(pk=pk).update(online=True, seen_at=heartbeat)
        if not sessions:
            return set()
        if ticket:
            taken, _ = DeviceTicket.objects.filter(
                device_id=pk, digest=ticket_digest(sessions[0], ticket), expires_at__gt=now,
            ).delete()
            if not taken:
                return None
        valid = set()
        for session in Session.objects.filter(session_key__in=sessions, expire_date__gt=now):
            data = session.get_decoded()
            if (data.get(SESSION_KEY) == str(row.member_id)
                    and secrets.compare_digest(data.get(HASH_SESSION_KEY, ""), row.member.get_session_auth_hash())):
                valid.add(session.pk)
        return valid
    except DatabaseError:
        # The worker also serves later connections outside Django's request lifecycle.
        connection.close()
        raise


class Link:
    def __init__(self, agent):
        self.agent = agent
        self.ready = False
        self.viewers = {}

    async def disconnect(self, code):
        await asyncio.gather(*(peer.close(code) for peer in [self.agent, *self.viewers]))


class Relay:
    def __init__(self):
        self.online = {}

    async def __call__(self, ws):
        try:
            pk, session = handshake(ws.request)
            first = await asyncio.wait_for(ws.recv(), AUTH_TIMEOUT)
            if session:
                await self.browser(ws, pk, session, message(first, "ticket", 43, 43)["ticket"])
            else:
                await self.computer(ws, pk, digest(message(first, "desktop", 43, 43)["desktop"]))
        except ConnectionClosed:
            pass
        except TimeoutError:
            await ws.close(1013)
        except (ValueError, LookupError, RecursionError, PermissionError):
            # Only confirmed revocation may erase the assistant's saved credential.
            await ws.close(1008)
        except DatabaseError:
            await ws.close(1011)

    async def browser(self, ws, pk, session, ticket):
        if session not in (await authorize(pk, [session], ticket=ticket) or ()):
            return await ws.close(DENIED)
        link = self.online.get(pk)
        if not link or not link.ready:
            return await ws.close(OFFLINE)
        # A second tab can share the login session, but never the selected thread or its replies.
        viewer = secrets.token_urlsafe(16)
        await ws.send(json.dumps({"ready": True, "viewer": viewer}))
        if self.online.get(pk) is not link:
            return await ws.close(OFFLINE)
        link.viewers[ws] = (session, viewer)
        try:
            async for frame in ws:
                command = message(frame, "command", 38, 12 * 1024)
                if session not in (await authorize(pk, [session]) or ()):
                    return await ws.close(DENIED)
                if self.online.get(pk) is not link:
                    return await ws.close(OFFLINE)
                try:
                    await link.agent.send(json.dumps({"viewer": viewer, **command}))
                except ConnectionClosed:
                    return await ws.close(OFFLINE)
        finally:
            link.viewers.pop(ws, None)
            if self.online.get(pk) is link:
                await link.agent.send(json.dumps({"left": viewer}))

    async def computer(self, ws, pk, credential):
        seen = timezone.now()
        if await authorize(pk, credential=credential, heartbeat=seen) is None:
            return await ws.close(DENIED)
        link = Link(ws)
        old, self.online[pk] = self.online.get(pk), link
        try:
            if old:
                await old.disconnect(OFFLINE)
            await ws.send(READY)
            link.ready = True
            last = time.monotonic()
            while self.online.get(pk) is link:
                try:
                    frame = await asyncio.wait_for(ws.recv(), last + HEARTBEAT - time.monotonic())
                    data = message(frame, "snapshot", 38, FRAME)
                except TimeoutError:
                    data = None
                if self.online.get(pk) is not link:
                    return
                heartbeat = timezone.now() if time.monotonic() - last >= HEARTBEAT else None
                viewers = link.viewers.copy()
                sessions = [session for session, _ in viewers.values()]
                valid = await authorize(pk, sessions, credential=credential, heartbeat=heartbeat)
                if valid is None:
                    return await link.disconnect(DENIED)
                if self.online.get(pk) is not link:
                    return
                if heartbeat:
                    seen, last = heartbeat, time.monotonic()
                for peer, (session, viewer) in viewers.items():
                    if peer not in link.viewers:
                        continue
                    if session not in valid:
                        await peer.close(DENIED)
                    elif data and data["viewer"] == viewer:
                        try:
                            await asyncio.wait_for(peer.send(json.dumps({"snapshot": data["snapshot"]})), 2)
                        except (ConnectionClosed, TimeoutError):
                            await peer.close(1013)
        finally:
            if self.online.get(pk) is link:
                del self.online[pk]
                await asyncio.gather(*(peer.close(OFFLINE) for peer in link.viewers))
                # Closing slow viewers can overlap a fresh connection from this computer.
                await Handoff.objects.filter(pk=pk, seen_at=seen).aupdate(online=False)


def server(host, port):
    logger = logging.getLogger("codex_access.relay")
    logger.setLevel(logging.WARNING)  # Debug frame/header logging would include tokens and cookies.
    return serve(Relay(), host, port, max_size=FRAME, max_queue=4, compression=None, ping_interval=HEARTBEAT,
                 ping_timeout=HEARTBEAT, close_timeout=2, server_header=None, logger=logger)
