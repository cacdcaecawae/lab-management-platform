"""Group-only totals from Magpie. Never cache the site ledger, caller IDs or account directory."""
import hashlib
import math
from time import monotonic

from django.core.cache.backends.locmem import LocMemCache
from django.utils import timezone
from rest_framework.exceptions import NotFound

from core import ai_service

from . import ledger, magpie
from .models import CodexGrant
from .pool import allowance

cache = LocMemCache("ai-group-insights", {"MAX_ENTRIES": 64})


def spend(rows):
    result = {}
    for period in ("today", "month", "total"):
        values = [row.get("spend", {}).get(period) for row in rows if isinstance(row.get("spend"), dict)]
        if len(values) != len(rows) or any(not isinstance(v, dict) for v in values):
            result[period] = None
            continue
        try:
            result[period] = {
                "calls": sum(ledger.number(v, "calls") for v in values),
                "cost": sum(magpie.cost(v) for v in values) if all(magpie.cost(v) is not None for v in values) else None,
                "unpriced": sum(ledger.number(v, "unpriced") for v in values if "unpriced" in v),
            }
        except magpie.Unavailable:
            result[period] = None
    return result


def totals(data, members):
    by = data.get("by")
    values = by.get("callerKey") if isinstance(by, dict) else None
    if not isinstance(values, list):
        raise magpie.Unavailable()
    found = {}
    for row in values:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise magpie.Unavailable()
        key = row["id"]
        if key not in members:
            continue
        if key in found or magpie.cost(row) is None:
            raise magpie.Unavailable()
        found[key] = {
            "calls": ledger.number(row, "calls"), "cost": magpie.cost(row), "tokens": ledger.tokens(row),
            "unpriced": ledger.number(row, "unpriced"),
        }
    return found


def points(series, caller, summary):
    result = []
    for bucket in series:
        by = bucket.get("by")
        children = by.get("callerKey") if isinstance(by, dict) else None
        if not isinstance(children, dict):
            raise magpie.Unavailable()
        part = children.get(caller, {"tokens": 0, "calls": 0, "cost": 0})
        if not isinstance(part, dict) or magpie.cost(part) is None:
            raise magpie.Unavailable()
        result.append({"cost": magpie.cost(part), "tokens": ledger.number(part, "tokens"),
                       "calls": ledger.number(part, "calls")})
    if any(not math.isclose(sum(p[k] for p in result), summary[k], abs_tol=1e-9) for k in ("tokens", "calls", "cost")):
        return None
    return result


def distribution(models, data, members, summaries, query):
    if not summaries:
        return []
    # A site's model totals include other groups. Intersect the two dimensions at the gateway.
    categories = data["by"].get("modelAt")
    if not isinstance(categories, list):
        return None
    available = [m for m in models if any(isinstance(c, dict) and c.get("id") == m for c in categories)]
    if len(available) > 8:
        return None
    result = []
    for model in available:
        provider, _, name = model.partition("/")
        rows = totals(query(provider=provider, model=name), members)
        if rows:
            result.append({"model": model, **{k: sum(v[k] for v in rows.values()) for k in ("cost", "tokens", "calls")}})
    for field in ("cost", "tokens", "calls"):
        group = sum(m[field] for m in summaries.values())
        if not math.isclose(sum(row[field] for row in result), group, abs_tol=1e-9):
            return None
    return result


def trends(period, members, models):
    deadline = monotonic() + 5

    def query(**params):
        remaining = deadline - monotonic()
        if remaining < .1:
            raise magpie.Unavailable()
        data = ledger.read("usage/requests", {"via": "gateway", "period": period, "limit": 1, **params},
                           timeout=min(4, remaining))
        if data.get("period") != period:
            raise magpie.Unavailable()
        return data

    data = query()
    series = data.get("series")
    if (not isinstance(series, list) or len(series) != {"today": 24, "7d": 7, "30d": 30}[period]
            or not all(isinstance(p, dict) for p in series)):
        raise magpie.Unavailable()
    times = [ledger.timestamp(point.get("time")) for point in series]
    now = timezone.now()
    end = sum(t <= now for t in times) if period == "today" else len(times)
    if not end or any(b <= a for a, b in zip(times, times[1:])):
        raise magpie.Unavailable()
    labels = [t.strftime("%H:%M" if period == "today" else "%m/%d") for t in times[:end]]
    summaries = totals(data, members)
    rows = []
    for caller, stats in summaries.items():
        series_for_member = points(series, caller, stats)
        if series_for_member is None:
            # Magpie limits each series dimension to 24 entries. The period totals retain every caller.
            try:
                filtered = query(callerKey=caller).get("series")
                if (isinstance(filtered, list) and all(isinstance(p, dict) for p in filtered)
                        and [p.get("time") for p in filtered] == [p.get("time") for p in series]):
                    series_for_member = points(filtered, caller, stats)
            except magpie.Unavailable:
                pass
        rows.append({"id": members[caller].member_id, "name": members[caller].member.display_name, **stats,
                     "points": series_for_member[:end] if series_for_member is not None else None})
    try:
        shares = distribution(models, data, members, summaries, query)
    except magpie.Unavailable:
        shares = None
    return {"labels": labels, "members": rows, "models": shares}


def overview(user, params):
    service = ai_service.current()
    if not service.unified or set(params) - {"period"}:
        raise NotFound()
    period = ledger.period_of(params)
    grants = list(CodexGrant.objects.filter(group_id=user.group_id, member__group_id=user.group_id,
                                            member__pending=False).exclude(caller="").select_related("member").order_by("pk"))
    models = service.allowed_models(user.group_id)
    revision = (ai_service.site().revision, user.group_id, period, models,
                [(g.member_id, g.member.display_name, g.identity, g.caller, g.changed_at) for g in grants])
    key = hashlib.sha256(repr(revision).encode()).hexdigest()
    current = cache.get(key)
    if current is not None:
        return current
    snapshot = magpie.request()
    members, entries = {}, []
    seen = set()
    for key_row in snapshot["keys"]:
        if key_row["id"] in seen:
            raise magpie.Unavailable()
        seen.add(key_row["id"])
    for grant in grants:
        try:
            entry = magpie.owned(grant, snapshot)
        except magpie.Unavailable:
            continue
        members[grant.caller] = grant
        entries.append(entry)
    result = {"spend": spend(entries), "incomplete": len(members) != len(grants),
              "as_of": timezone.now(), "trend": None, "accounts": None}
    try:
        result["accounts"] = allowance(snapshot, models)
    except magpie.Unavailable:
        pass
    try:
        result["trend"] = trends(period, members, models) if members else {"members": [], "labels": [], "models": []}
    except magpie.Unavailable:
        pass
    if result["accounts"] is not None and result["trend"] is not None:
        cache.set(key, result, 20)
    return result
