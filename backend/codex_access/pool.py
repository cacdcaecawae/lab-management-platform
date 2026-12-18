"""Map only cached allowance windows of this group's eligible accounts to anonymous rows."""
from datetime import timedelta

from django.utils import timezone

from . import ledger, magpie

PLANS = {"free": "Free", "plus": "Plus", "pro": "Pro", "team": "Team", "business": "Business",
         "enterprise": "Enterprise", "edu": "Edu", "max": "Max"}
HOURS = {"5 hours": 5, "5h": 5, "5 hour": 5, "weekly": 168, "week": 168, "7 days": 168, "7d": 168}


def window(item, hours, now, read_at):
    if item.get("unlimited") or item.get("text") or item.get("balance") is not None:
        return None
    used = item.get("used")
    if type(used) not in (int, float) or not 0 <= used <= 100:
        return None
    reset = ledger.timestamp(item["resetsAt"]) if item.get("resetsAt") else None
    elapsed = None
    if item.get("notReadSince") or (reset and reset <= now):
        return None
    if reset:
        span = timedelta(hours=hours)
        if read_at and read_at < reset - span:
            return None
        if reset - now <= span:
            elapsed = 100 * (1 - (reset - now) / span)
    return {"used": used, "reset": reset, "elapsed": elapsed,
            "blocked": used == 100 and not (item.get("credits") or item.get("aside"))}


def account(item, quota, now):
    plan = PLANS.get(str(item.get("plan") or quota.get("plan")).lower())
    if not plan:
        plan = "API" if item.get("kind") == "key" else "订阅"
    value = quota.get("readAt") or quota.get("asOf")
    read_at = ledger.timestamp(value) if value else None
    slots = {}
    stale = bool(quota.get("readError") or quota.get("error"))
    windows = quota.get("windows") or []
    if not isinstance(windows, list):
        raise magpie.Unavailable()
    for w in windows:
        if not isinstance(w, dict) or w.get("lane") or w.get("pool") or w.get("group"):
            continue
        hours = HOURS.get(str(w.get("name")).lower())
        if hours:
            part = window(w, hours, now, read_at)
            stale |= part is None
            slots[hours] = part
    if item.get("on") is not True:
        state = "off"
    elif stale:
        state = "stale"
    elif any(w and w["blocked"] for w in slots.values()):
        state = "spent"
    else:
        state = "ready" if slots else "unknown"
    return {"plan": plan, "state": state, "short": slots.get(5), "week": slots.get(168), "read_at": read_at}


def allowance(snapshot, models):
    group = magpie.pool(snapshot)
    pins = None
    if group:
        allowed = next(g["accounts"] for g in snapshot["accountGroups"]
                       if isinstance(g, dict) and g.get("id") == group[0][1:])
        pins = {pin for pin in allowed if isinstance(pin, str)}
    catalog = ledger.read("accounts", {"models": 1}, timeout=2).get("data")
    quotas = ledger.read("quotas", {"kept": 1, "holds": 0}, timeout=2).get("data")
    if not isinstance(catalog, list) or not isinstance(quotas, list):
        raise magpie.Unavailable()
    now = timezone.now()
    visible = {}
    for item in catalog:
        if not isinstance(item, dict) or not isinstance(item.get("models"), list):
            continue
        pin = item.get("pin")
        if (not isinstance(pin, str) or not pin or (pins is not None and pin not in pins)
                or pin.partition("/")[0] != item.get("provider")):
            continue
        if not any(f'{item["provider"]}/{m}' in models for m in item["models"] if isinstance(m, str)):
            continue
        matched = [q for q in quotas if isinstance(q, dict) and q.get("pin") == pin
                   and q.get("provider") == item["provider"]]
        visible[pin] = account(item, matched[0] if len(matched) == 1 else {}, now)
    return [visible[pin] for pin in sorted(visible)]
