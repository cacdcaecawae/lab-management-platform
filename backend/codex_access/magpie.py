"""Only gateway caller keys, never upstream accounts, sign-ins or client prompts."""
import hashlib
import json
import re
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from django.conf import settings
from rest_framework.exceptions import APIException

from core.exceptions import Conflict
from core.modules import codex_configured as configured


class Unavailable(APIException):
    status_code = 503
    default_detail = "无法确认网关状态，请稍后刷新或联系运维"
    default_code = "codex_gateway_unavailable"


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


def matches_limit(row, tokens):
    limit = row.get("limit")
    return (isinstance(limit, dict) and limit.get("period") == "month" and not limit.get("cacheReads")
            and type(limit.get("tokens")) is int and limit["tokens"] == tokens)


def stage_limit(grant):
    snapshot = request()
    if missing(grant, snapshot["keys"]):
        raise Conflict("网关记录缺失，请刷新并核对历史用量后重建")
    row = {}
    if grant.caller or any(k.get("name") == grant.label for k in snapshot["keys"]):
        row = owned(grant, snapshot)
        grant.caller = row["id"]
    # An earlier write may still be in flight, including after a local pause.
    if grant.unconfirmed_tokens and not matches_limit(row, grant.unconfirmed_tokens):
        raise Conflict("上次额度仍未确认，已暂停。请稍后重试，持续不一致时联系运维核对网关。")
    grant.sync_pending = not matches_limit(row, grant.monthly_tokens)
    grant.unconfirmed_tokens = grant.monthly_tokens if grant.sync_pending else None


def write_limit(grant):
    if not grant.caller:
        # Names are not unique in Magpie. Only create after the hold is committed.
        try:
            row = owned(grant, request("add-key", name=grant.label, readOnly=True))
        except Unavailable:
            try:
                row = owned(grant, request())
            except Unavailable:
                grant.unconfirmed_tokens = 0
                return False
        grant.caller = row["id"]
    try:
        row = change(grant, "limit-key", limit={"period": "month", "tokens": grant.monthly_tokens})
    except Unavailable:
        try:
            row = owned(grant, request())
        except Unavailable:
            return False
    return matches_limit(row, grant.monthly_tokens)


def confirmed_caller(grant, snapshot):
    if not grant.caller:
        return None
    row = owned(grant, snapshot)
    return row if matches_limit(row, grant.monthly_tokens) else None


def pool(snapshot):
    # Magpie keeps an account group as "@<its random id>", whether the site names it by id or by name.
    if not settings.PHASE_CODEX_POOL:
        return []
    ref = settings.PHASE_CODEX_POOL.lower()
    groups = snapshot.get("accountGroups")
    if not isinstance(groups, list):
        raise Unavailable()
    groups = [g for g in groups if isinstance(g, dict) and isinstance(g.get("id"), str) and g["id"]]
    found = [g for g in groups if g["id"].lower() == ref] or [
        g for g in groups if isinstance(g.get("name"), str) and g["name"].lower() == ref]
    if len(found) != 1 or not isinstance(found[0].get("accounts"), list):
        raise Unavailable()
    # Magpie permits every account of a provider absent from a nonempty group.
    providers = {a.partition("/")[0].lower() for a in found[0]["accounts"]
                 if isinstance(a, str) and re.fullmatch(r"[\w.-]+/[^!\s].*", a)}
    if any(m.partition("/")[0].lower() not in providers for m in settings.PHASE_CODEX_MODELS):
        raise Unavailable()
    return ["@" + found[0]["id"]]


def matches_access(row, accounts):
    models = row.get("models")
    return (not row.get("off") and not row.get("readOnly") and row.get("mcp") == ["-"]
            and isinstance(models, list) and all(isinstance(m, str) for m in models)
            and sorted(models) == sorted(settings.PHASE_CODEX_MODELS)
            and (row.get("accounts") or []) == accounts)


def pool_allows(grant):
    if not settings.PHASE_CODEX_POOL:
        return True
    # Editing a group also changes the routing of keys already in use.
    try:
        snapshot = request()
        row = confirmed_caller(grant, snapshot)
        return row is not None and matches_access(row, pool(snapshot))
    except Unavailable:
        return False


def rotate(grant, row, accounts):
    if row.get("mcp") != ["-"]:
        change(grant, "mcp-key", mcp=["-"])
    if row.get("models") != settings.PHASE_CODEX_MODELS:
        change(grant, "models-key", models=settings.PHASE_CODEX_MODELS)
    if (row.get("accounts") or []) != accounts:
        change(grant, "accounts-key", accounts=accounts)
    if row.get("readOnly"):
        change(grant, "access-key", readOnly=False)
    if row.get("off"):
        change(grant, "on-key")
    result = request("rotate-key", key=grant.caller)
    row = owned(grant, result)
    if not matches_limit(row, grant.monthly_tokens):
        raise Unavailable()
    secret = result.get("secret")
    if (pool(result) != accounts or not matches_access(row, accounts) or not isinstance(secret, str)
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
