"""Only gateway caller keys, never upstream accounts, sign-ins or client prompts."""
import hashlib
import json
import re
from http.client import HTTPException

from cryptography.fernet import InvalidToken
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import APIException

from core import ai_gateway, ai_service
from core.exceptions import Conflict
from core.modules import codex_configured as configured


class Unavailable(APIException):
    status_code = 503
    default_detail = "无法确认网关状态，请稍后刷新或联系运维"
    default_code = "codex_gateway_unavailable"


class NotSent(Unavailable):
    """A write did not leave Phase. A timeout after sending is always ambiguous."""


class ResetUnsupported(Unavailable):
    default_detail = "网关未提供额度重置接口，请联系运维核对版本。"


def policy():
    service = ai_service.current()
    fields = [service.pool, service.url]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def key_cipher(grant):
    purpose = f"caller:{grant.group_id}:{grant.member_id}:{grant.identity}:{grant.caller}:{policy()}"
    return ai_service.cipher(ai_service.current().url, purpose)


def internal_key(grant):
    if not grant.sealed_key:
        raise Unavailable()
    try:
        return key_cipher(grant).decrypt(grant.sealed_key).decode()
    except InvalidToken:
        raise Unavailable() from None


def request(action="", **body):
    if not configured():
        raise Unavailable()
    service = ai_service.current()
    try:
        url = service.url + ai_gateway.ADMIN_PATH + ("/" + action if action else "")
        data = json.dumps(body).encode() if body else None
        with ai_gateway.exchange(url, data, "application/json", service.admin_key, service.managed, 4) as response:
            if action == "reset-limit-key" and response.status in (404, 405):
                raise ResetUnsupported()
            if response.status != 200:
                raise Unavailable()
            result = json.loads(response.read(4 * 1024**2))
    except ai_gateway.NotSent:
        if data is None:
            # A failed check after a rotation says nothing about the preceding write.
            raise Unavailable() from None
        raise NotSent() from None
    except (OSError, HTTPException, ValueError, RecursionError, ai_gateway.Unavailable):
        raise Unavailable() from None
    if not isinstance(result, dict):
        raise Unavailable()
    if action == "models":
        return result
    if not isinstance(result.get("keys"), list):
        raise Unavailable()
    if not all(isinstance(k, dict) and isinstance(k.get("id"), str) and k["id"] for k in result["keys"]):
        raise Unavailable()
    return result


def catalog(key):
    """Use the member's credential, never the admin's directory, for chat choices."""
    service = ai_service.current()
    try:
        with ai_gateway.exchange(service.url + "/models", None, "application/json", key, True, 5) as response:
            if response.status != 200:
                raise Unavailable()
            data = json.loads(response.read(4 * 1024**2))
    except (OSError, HTTPException, ValueError, RecursionError, ai_gateway.Unavailable):
        raise Unavailable() from None
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise Unavailable()
    choices = {}
    for item in data["data"]:
        model = item.get("id") if isinstance(item, dict) else None
        if not isinstance(model, str) or len(model) > 128 or not ai_gateway.MODEL_ID.fullmatch(model):
            continue
        name = item.get("display_name")
        if not isinstance(name, str) or not name.strip() or len(name) > 128 or not name.isprintable():
            name = model.partition("/")[2]
        levels = item.get("reasoning_levels")
        if not isinstance(levels, list):
            options = item.get("supported_reasoning_levels")
            levels = [p.get("effort") for p in options if isinstance(p, dict)] if isinstance(options, list) else []
        efforts = [v for v in ("none", "minimal", "low", "medium", "high", "xhigh", "max") if v in levels]
        choices[model] = {"id": model, "name": name, "efforts": efforts}
    return list(choices.values())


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


def limit_for(grant, amount):
    return {"period": grant.quota_period, "cost": amount / 100}


def matches_limit(row, grant, amount):
    limit = row.get("limit")
    if not isinstance(limit, dict) or limit.get("cacheReads") or limit.get("model") or row.get("moreLimits"):
        return False
    expected = limit_for(grant, amount)
    return (limit.get("period") == expected["period"]
            and type(limit.get("tokens", 0)) is int and limit.get("tokens", 0) == expected.get("tokens", 0)
            and type(limit.get("cost", 0)) in (float, int) and limit.get("cost", 0) == expected.get("cost", 0))


def initial_caller(row, grant):
    # A new caller must still be read-only, with no limit or exactly the initial one.
    return (not row.get("off") and row.get("readOnly") is True
            and ((not row.get("limit") and not row.get("moreLimits")) or matches_limit(row, grant, grant.quota_amount)))


def stage_limit(grant, amount, period):
    snapshot = request()
    if missing(grant, snapshot["keys"]):
        raise Conflict("网关记录缺失，请刷新并核对历史用量后重建")
    row = {}
    if grant.caller or any(k.get("name") == grant.label for k in snapshot["keys"]):
        row = owned(grant, snapshot)
        grant.caller = row["id"]
    # An earlier write may still be in flight, including after a local pause.
    if grant.pending_amount and not matches_limit(row, grant, grant.pending_amount):
        raise Conflict("上次额度仍未确认，已暂停。请稍后重试，持续不一致时联系运维核对网关。")
    grant.quota_amount, grant.quota_period = amount, period
    grant.sync_pending = not matches_limit(row, grant, grant.quota_amount)
    grant.pending_amount = grant.quota_amount if grant.sync_pending else None


def write_limit(grant):
    if not grant.caller:
        # Names are not unique in Magpie. Only create after the hold is committed.
        try:
            row = owned(grant, request("add-key", name=grant.label, readOnly=True))
        except Unavailable as error:
            if grant.first_use and isinstance(error, NotSent):
                grant.pending_amount = None
                return False
            try:
                row = owned(grant, request())
            except Unavailable:
                grant.pending_amount = 0
                return False
        if grant.first_use and not initial_caller(row, grant):
            grant.pending_amount = 0
            return False
        grant.caller = row["id"]
        if grant.first_use and matches_limit(row, grant, grant.quota_amount):
            return True
    try:
        row = change(grant, "limit-key", limit=limit_for(grant, grant.quota_amount))
    except Unavailable as error:
        if grant.first_use and isinstance(error, NotSent):
            grant.pending_amount = None
            return False
        try:
            row = owned(grant, request())
        except Unavailable:
            return False
    return matches_limit(row, grant, grant.quota_amount) and (not grant.first_use or initial_caller(row, grant))


def confirmed_caller(grant, snapshot):
    if not grant.caller:
        return None
    row = owned(grant, snapshot)
    return row if matches_limit(row, grant, grant.quota_amount) else None


def pool(snapshot):
    ref = ai_service.current().pool
    if not ref:
        return []
    try:
        group, providers = ai_gateway.account_group(snapshot.get("accountGroups"), ref)
    except ai_gateway.Unavailable:
        raise Unavailable() from None
    # accountNames covers current keys and subscriptions, including disabled providers.
    # A provider may have appeared since the site was configured. Never rely on the saved model list.
    names = snapshot.get("accountNames")
    if not providers or not isinstance(names, dict) or not names:
        raise Unavailable()
    if any(pin.rpartition("/")[0].lower() not in providers for pin in names):
        accounts = request("models").get("accounts")
        if (not isinstance(accounts, list) or not accounts or any(
                not isinstance(a, dict) or not isinstance(a.get("provider"), str)
                or a["provider"].lower() not in providers for a in accounts)):
            raise Unavailable()
    return ["@" + group]


def matches_access(row, accounts):
    return (not row.get("off") and not row.get("readOnly") and row.get("mcp") == ["-"]
            and (not accounts or row.get("accounts") == accounts))


def pool_allows(grant):
    if not ai_service.current().pool:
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
    if accounts and row.get("accounts") != accounts:
        change(grant, "accounts-key", accounts=accounts)
    if row.get("readOnly"):
        change(grant, "access-key", readOnly=False)
    if row.get("off"):
        change(grant, "on-key")
    result = request("rotate-key", key=grant.caller)
    row = owned(grant, result)
    if not matches_limit(row, grant, grant.quota_amount):
        raise Unavailable()
    secret = result.get("secret")
    if (pool(result) != accounts or not matches_access(row, accounts) or not isinstance(secret, str)
            or not re.fullmatch(r"[!-~]{32,192}", secret)
            or secret in (ai_service.current().admin_key, ai_service.current().web_key)):
        raise Unavailable()
    return secret


def cost(values):
    value = values.get("cost")
    return value if type(value) in (float, int) and 0 <= value < 2**53 else None


def usage(row):
    spend = row.get("spend")
    if not isinstance(spend, dict):
        return None
    result = {}
    fields = ("calls",)
    for period in ("today", "month", "total"):
        values = spend.get(period)
        if not isinstance(values, dict) or any(type(values.get(k)) is not int or values[k] < 0 for k in fields):
            return None
        result[period] = {k: values[k] for k in fields}
        result[period]["cost"] = cost(values)
    return result


def instant(value):
    if isinstance(value, str):
        try:
            parsed = parse_datetime(value)
            if parsed and parsed.tzinfo:
                return parsed
        except (ValueError, OverflowError):
            pass
    return None


def quota(grant, entry, spend):
    if not grant or not grant.quota_period:
        return None
    period = grant.quota_period
    result = {"period": period, "amount": grant.quota_amount / 100, "used": None, "reset": None}
    if grant.pk is None:
        result["used"] = 0
        return result
    if not grant.quota_amount or not entry or not matches_limit(entry, grant, grant.quota_amount):
        return result
    # Spend has no week. Magpie's used window also respects any explicit reset of this key.
    values = entry.get("used")
    if isinstance(values, dict) and values.get("period") == period:
        result["reset"] = instant(values.get("reset"))
        since = instant(entry["limit"].get("since"))
        if since and since == instant(values.get("start")):
            result["since"] = since
    elif values is None and period == "month" and spend and not entry["limit"].get("since"):
        values = spend["month"]
    else:
        return result
    result["used"] = cost(values)
    return result


def reset_pending(grant, entry):
    if not grant.pending_reset_start:
        return False
    used = entry.get("used") if entry else None
    start = instant(used.get("start")) if isinstance(used, dict) else None
    return not start or start <= grant.pending_reset_start


def reset_window(grant, entry, budget, accounts):
    """Only a live Magpie window can be reset. Never use a monthly ledger fallback."""
    if (not grant.caller or grant.quota_period not in ("week", "month")
            or grant.sync_pending or grant.pending_amount is not None or grant.first_use
            or not budget or not budget["used"] or not budget["reset"] or not entry
            or any(entry.get(k) for k in ("admin", "lan", "browser"))
            or not matches_access(entry, accounts) or reset_pending(grant, entry)):
        return None
    used = entry["used"]
    start, end = instant(used.get("start")), budget["reset"]
    if (not start or not start <= timezone.now() < end
            or type(used.get("costLimit")) not in (int, float) or used["costLimit"] != budget["amount"]):
        return None
    return {"start": start.isoformat(), "end": end.isoformat(), "used": budget["used"]}


def reset_confirmed(grant, end):
    """Send once. A lost reply permits a read, never a second reset."""
    try:
        entry = change(grant, "reset-limit-key")
    except (NotSent, ResetUnsupported):
        raise
    except Unavailable:
        entry = owned(grant, request())
    budget = quota(grant, entry, None)
    since = budget.get("since")
    return bool(since and grant.pending_reset_start < since < end
                and budget["reset"] == end and budget["used"] is not None)
