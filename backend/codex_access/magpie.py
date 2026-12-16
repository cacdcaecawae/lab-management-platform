"""Only gateway caller keys, never upstream accounts, sign-ins or client prompts."""
import hashlib
import json
import re
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from django.conf import settings
from rest_framework.exceptions import APIException


class Unavailable(APIException):
    status_code = 503
    default_detail = "无法确认网关状态，请稍后刷新或联系运维"
    default_code = "codex_gateway_unavailable"


def configured():
    return bool(settings.PHASE_CODEX_GATEWAY and settings.PHASE_CODEX_ADMIN_KEY and settings.PHASE_CODEX_MODELS
                and all(re.fullmatch(r"[\w.-]+/[\w.-]+", m) for m in settings.PHASE_CODEX_MODELS)
                and not settings.PHASE_CODEX_POOL.startswith(("!", "@")))


def policy():
    return hashlib.sha256(json.dumps([settings.PHASE_CODEX_MODELS, settings.PHASE_CODEX_POOL,
                                      settings.PHASE_CODEX_GATEWAY]).encode()).hexdigest()


def request(action="", **body):
    if not configured():
        raise Unavailable()
    try:
        target = urlsplit(settings.PHASE_CODEX_GATEWAY)
        if (not target.hostname or target.scheme not in ("http", "https") or target.username is not None
                or target.query or target.fragment):
            raise Unavailable()
        transport = HTTPSConnection if target.scheme == "https" else HTTPConnection
        client = transport(target.hostname, target.port, timeout=4)
        path = target.path + "/magpie/admin/gateway-keys" + ("/" + action if action else "")
        try:
            client.request("POST" if action else "GET", path, json.dumps(body).encode() if action else None, {
                "Authorization": "Bearer " + settings.PHASE_CODEX_ADMIN_KEY, "Content-Type": "application/json",
            })
            with client.getresponse() as response:
                if response.status != 200:
                    raise Unavailable()
                result = json.loads(response.read(4 * 1024**2))
        finally:
            client.close()
    except (OSError, HTTPException, ValueError, RecursionError):
        raise Unavailable() from None
    if not isinstance(result, dict) or not isinstance(result.get("keys"), list):
        raise Unavailable()
    if not all(isinstance(k, dict) and isinstance(k.get("id"), str) and k["id"] for k in result["keys"]):
        raise Unavailable()
    return result


def missing(grant, keys):
    return bool(grant.caller) and not any(k["id"] == grant.caller or k.get("name") == grant.label for k in keys)


def owned(grant, result):
    matches = [k for k in result["keys"] if k.get("name") == grant.label]
    if len(matches) != 1:
        raise Unavailable()
    row = matches[0]
    if ((grant.caller and row["id"] != grant.caller) or len(row["id"]) > 128
            or any(row.get(f) for f in ("admin", "lan", "browser"))):
        raise Unavailable()
    return row


def change(grant, action, **fields):
    result = request(action, key=grant.caller, **fields)
    return owned(grant, result)


def set_limit(grant):
    # Like spend.month, exclude cached input from the monthly limit.
    row = change(grant, "limit-key", limit={"period": "month", "tokens": grant.monthly_tokens})
    check_limit(grant, row)


def sync_limit(grant):
    try:
        set_limit(grant)
    except Unavailable:
        # The write may have succeeded. Verify the intended value before allowing further requests.
        try:
            check_limit(grant, owned(grant, request()))
        except Unavailable:
            return False
    return True


def check_limit(grant, row):
    limit = row.get("limit")
    if (not isinstance(limit, dict) or limit.get("period") != "month" or limit.get("cacheReads")
            or limit.get("tokens") != grant.monthly_tokens):
        raise Unavailable()


def prepare(grant):
    snapshot = request()
    # A lost response after add-key can leave a read-only entry. Reuse that identity on retry.
    if not grant.caller and not any(k.get("name") == grant.label for k in snapshot["keys"]):
        snapshot = request("add-key", name=grant.label, readOnly=True)
    row = owned(grant, snapshot)
    grant.caller = row["id"]
    accounts = ["@" + settings.PHASE_CODEX_POOL] if settings.PHASE_CODEX_POOL else []
    change(grant, "mcp-key", mcp=["-"])
    change(grant, "models-key", models=settings.PHASE_CODEX_MODELS)
    change(grant, "accounts-key", accounts=accounts)
    set_limit(grant)
    if row.get("readOnly"):
        change(grant, "access-key", readOnly=False)
    if row.get("off"):
        change(grant, "on-key")
    return accounts


def rotate(grant, accounts):
    result = request("rotate-key", key=grant.caller)
    row = owned(grant, result)
    check_limit(grant, row)
    secret = result.get("secret")
    models = row.get("models")
    if (row.get("off") or row.get("readOnly") or row.get("mcp") != ["-"]
            or not isinstance(models, list) or not all(isinstance(m, str) for m in models)
            or sorted(models) != sorted(settings.PHASE_CODEX_MODELS)
            or (row.get("accounts") or []) != accounts or not isinstance(secret, str)
            or not re.fullmatch(r"[!-~]{32,192}", secret) or secret == settings.PHASE_CODEX_ADMIN_KEY):
        raise Unavailable()
    return secret


def usage(row):
    spend = row.get("spend")
    if not isinstance(spend, dict):
        return None
    result = {}
    for period in ("today", "month", "total"):
        values = spend.get(period)
        if not isinstance(values, dict) or any(type(values.get(k)) is not int or values[k] < 0 for k in ("calls", "tokens")):
            return None
        result[period] = {k: values[k] for k in ("calls", "tokens")}
    return result
