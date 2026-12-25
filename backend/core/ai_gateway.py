"""Bounded Magpie requests. No redirects, ambient proxy credentials or logging of upstream bodies."""
import ipaddress
import json
import re
import socket
import time
from contextlib import contextmanager, suppress
from http.client import HTTPConnection, HTTPSConnection
from threading import Timer
from urllib.parse import urlencode, urlsplit

from .ai_service import LOCAL

RESPONSE_DEADLINE = 150
ADMIN_PATH = "/magpie/admin/gateway-keys"
# Web chat names its conversation to the gateway; 我的用量 tells web from local Codex requests by this prefix.
WEB_SESSION = "phase-web-"


class Unavailable(Exception):
    pass


class NotSent(Unavailable):
    """Failed before any HTTP request bytes could reach the gateway."""


def public_ip(host):
    address = ipaddress.ip_address(host)
    if address.version == 6 and (address.is_reserved or address.is_site_local or address.sixtofour or address.teredo):
        return False
    return address.is_global and not address.is_multicast and not address.is_reserved


def normalize(address):
    if address == LOCAL:
        return LOCAL
    if "://" not in address:
        address = "https://" + address
    if not re.fullmatch(r"https://(?:[a-zA-Z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]+)?(?:/v1)?/?", address):
        raise ValueError
    target = urlsplit(address)
    host = target.hostname
    if not host or target.port == 0:
        raise ValueError
    if ":" in host or all(c in "0123456789." for c in host):
        if not public_ip(host):
            raise ValueError
    elif "." not in host or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                               for part in host.split(".")):
        raise ValueError
    authority = f"[{host}]" if ":" in host else host
    port = f":{target.port}" if target.port not in (None, 443) else ""
    return f"https://{authority}{port}/v1"


def public_connect(address, timeout, source_address):
    # Check every answer at connect time. Keep the original hostname for SNI and certificate verification.
    candidates = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
    if not candidates or not all(public_ip(item[4][0]) for item in candidates):
        raise ValueError
    # A gateway may publish both families while the Phase host only has IPv4 connectivity.
    deadline = time.monotonic() + timeout
    for index, candidate in enumerate(candidates):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        try:
            return socket.create_connection((candidate[4][0], address[1]), remaining, source_address)
        except OSError:
            if index == len(candidates) - 1:
                raise


@contextmanager
def exchange(url, data, content_type, key=None, managed=False, seconds=None, *, params=None, session=None, account=None):
    target = urlsplit(url)
    if (target.scheme not in {"http", "https"} or not target.hostname or target.username is not None
            or target.query or target.fragment):
        raise Unavailable
    if managed and target.scheme != "https" and not url.startswith(LOCAL + "/"):
        raise Unavailable
    connection = HTTPSConnection if target.scheme == "https" else HTTPConnection
    seconds = seconds or RESPONSE_DEADLINE
    deadline = time.monotonic() + seconds
    client = connection(target.hostname, target.port, timeout=min(45, seconds))
    if managed and target.scheme == "https":
        client._create_connection = public_connect
    headers = {"Content-Type": content_type}
    if hasattr(data, "read"):  # a stored file: without its size http.client would send it in chunks
        headers["Content-Length"] = str(data.size)
    if key:
        headers["Authorization"] = f"Bearer {key}"
        headers["Accept"] = "text/event-stream" if target.path.endswith("/responses") else "application/json"
    if session:
        headers["X-Magpie-Session"] = session
    if account:  # only this account answers, also one switched off in the gateway
        headers["X-Magpie-Account"] = account
    try:
        try:
            client.connect()
        except (OSError, ValueError) as exc:
            raise NotSent() from exc
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise NotSent
        transport = client.sock
        if seconds > RESPONSE_DEADLINE:
            transport.settimeout(seconds)

        def interrupt():
            # An idle timeout alone cannot stop a peer trickling an incomplete header or SSE line.
            with suppress(OSError):
                transport.shutdown(socket.SHUT_RDWR)

        timer = Timer(remaining, interrupt)
        timer.daemon = True
        timer.start()
        try:
            # Keep configured URLs query-free. Only callers in the backend construct query parameters.
            path = target.path + ("?" + urlencode(params) if params else "")
            client.request("GET" if data is None else "POST", path, data, headers)
            with client.getresponse() as response:
                yield response
        finally:
            timer.cancel()
    finally:
        client.close()


def events(response, line_limit=2**20):
    """Join SSE data lines within a frame, tolerate keepalives and CRLF, bound malformed streams."""
    deadline = time.monotonic() + RESPONSE_DEADLINE
    lines, total = [], 0
    while True:
        line = response.readline(line_limit + 1)
        total += len(line)
        if total > 8 * line_limit or len(line) > line_limit or time.monotonic() > deadline:
            raise Unavailable
        if not line.strip() and lines:
            raw = b"\n".join(lines)
            lines = []
            if raw == b"[DONE]":
                return
            item = json.loads(raw)
            if not isinstance(item, dict):
                raise Unavailable
            yield item
        elif line.startswith(b"data:"):
            lines.append(line[5:].strip())
        if not line:
            return


MODEL_ID = re.compile(r"^[\w.-]+/[\w.+:/-]+\Z")


def account_group(groups, ref):
    # Magpie keeps an account group as "@<its random id>", whether the site names it by id or by name.
    ref = ref.lower()
    if not isinstance(groups, list):
        raise Unavailable()
    groups = [g for g in groups if isinstance(g, dict) and isinstance(g.get("id"), str) and g["id"]]
    found = [g for g in groups if g["id"].lower() == ref] or [
        g for g in groups if isinstance(g.get("name"), str) and g["name"].lower() == ref]
    if len(found) != 1 or not isinstance(found[0].get("accounts"), list):
        raise Unavailable()
    # Magpie permits every account of a provider absent from a nonempty group.
    # Remote entries are remote/provider/id. Only the last slash separates the account.
    providers = {a.rpartition("/")[0].lower() for a in found[0]["accounts"]
                 if isinstance(a, str) and re.fullmatch(r"[\w.-]+(?:/[\w.-]+)?/[^!/\s][^/\s]*", a)}
    return found[0]["id"], providers
