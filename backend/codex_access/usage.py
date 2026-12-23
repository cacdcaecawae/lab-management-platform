import re

from rest_framework.exceptions import NotFound, ValidationError

from core.ai_gateway import WEB_SESSION
from core.params import plain_int

from . import magpie, shared
from .ledger import model_id, number, period_of, points, read, series_with_labels, timestamp, tokens

PAGE_SIZE = 20
EFFORT = re.compile(r"[a-z_]{1,16}")


def record(row, caller, selected):
    if (not isinstance(row, dict) or row.get("callerKeyId") != caller
            or row.get("rejected") or row.get("source") not in (None, "", "through")):
        raise magpie.Unavailable()
    provider, model = row.get("provider"), row.get("model")
    name = f"{provider}/{model}" if isinstance(provider, str) and isinstance(model, str) else ""
    if not model_id(name):
        name = "历史模型"
    if selected and name.lower() != selected.lower():
        raise magpie.Unavailable()
    # Magpie splits cached tokens out of input. A provider which withholds cache data is not a cache miss.
    unknown = row.get("cache_unknown")
    effort = row.get("effort")
    return {
        "time": timestamp(row.get("t")), "model": name, "ok": 200 <= number(row, "status") < 300,
        "duration": number(row, "ms"),
        "first": number(row, "ttft_ms") if row.get("ttft_ms") else None,
        "text": number(row, "first_text_ms") if row.get("first_text_ms") else None,
        "input": number(row, "in"), "output": number(row, "out"),
        "cache_read": None if unknown else number(row, "cache_read"),
        "cache_write": None if unknown else number(row, "cache_write"),
        "cost": magpie.cost(row) if row.get("priced") is True else None,
        "fast": row.get("tier_sent") == "priority",
        "effort": effort if isinstance(effort, str) and EFFORT.fullmatch(effort) else None,
        "web": isinstance(row.get("session"), str) and row["session"].startswith(WEB_SESSION),
    }


def personal_trend(data, caller, summary, totals):
    # A page of verified records remains useful if the gateway omits or truncates the chart.
    if not summary or totals["cost"] is None:
        return None
    try:
        series, labels = series_with_labels(data, data["period"])
        # `total` also lists a failed try handed on to another account. `calls` and the series leave it out.
        values = points(series, caller, {"calls": number(summary, "calls"), **totals})
    except magpie.Unavailable:
        return None
    return {"labels": labels, "points": values} if values is not None else None


def personal(user, params):
    if set(params) - {"period", "model", "page"}:
        raise NotFound()
    period = period_of(params)
    page = plain_int(params.get("page", "1"), digits=8)
    model = params.get("model")
    if not page or (model and not model_id(model)):
        raise ValidationError("请核对页码和模型")
    grant = shared.active(user).first()
    if not grant and shared.has_default(user):
        return {
            "quota": magpie.quota(shared.initial(user), None, None), "models": [], "count": 0, "results": [],
            "trend": None, "tokens": 0, "cost": 0, "unpriced": 0,
        }
    if not grant or not grant.caller or not grant.quota_period:
        raise NotFound()
    entry = magpie.confirmed_caller(grant, magpie.request())
    if not entry:
        raise magpie.Unavailable()
    offset = (page - 1) * PAGE_SIZE
    query = {"callerKey": grant.caller, "period": period, "via": "through", "limit": PAGE_SIZE, "offset": offset}
    if model:
        provider, _, name = model.partition("/")
        query.update(provider=provider, model=name)
    data = read("usage/requests", query)
    rows, by = data.get("rows"), data.get("by")
    total = number(data, "total")
    if (data.get("period") != period or number(data, "offset") != offset or not isinstance(rows, list)
            or len(rows) != max(0, min(PAGE_SIZE, total - offset)) or not isinstance(by, dict)):
        raise magpie.Unavailable()
    # The callerKey facet intentionally lists other callers even on a filtered page.
    # Only the current key's own aggregate may leave the server, including on an empty page.
    parts = by.get("callerKey", [])
    if not isinstance(parts, list):
        raise magpie.Unavailable()
    matches = [p for p in parts if isinstance(p, dict) and p.get("id") == grant.caller]
    if len(matches) != int(total > 0):
        raise magpie.Unavailable()
    summary = matches[0] if matches else None
    if summary and "calls" in data and number(summary, "calls") != number(data, "calls"):
        raise magpie.Unavailable()
    items = [record(row, grant.caller, model) for row in rows]
    seen = {r["model"] for r in items}
    models = [m for m in seen if model_id(m)]
    # The modelAt breakdown retains the caller filter across pages. Ignore inconsistent facets.
    parts = by.get("modelAt")
    if not model and summary and 0 < len(items) < total and isinstance(parts, list):
        counts = {p["id"]: p["calls"] for p in parts if isinstance(p, dict) and model_id(p.get("id"))
                  and type(p.get("calls")) is int and p["calls"] >= 0}
        if len(counts) == len(parts) and sum(counts.values()) == summary.get("calls") <= total and seen <= counts.keys():
            models = list(counts)
    totals = {
        "tokens": tokens(summary) if summary else 0,
        "cost": magpie.cost(summary) if summary else 0,
        "unpriced": number(summary, "unpriced") if summary else 0,
    }
    trend = personal_trend(data, grant.caller, summary, totals)
    if not shared.active(user).filter(pk=grant.pk, identity=grant.identity, caller=grant.caller).exists():
        raise NotFound()
    return {
        "quota": magpie.quota(grant, entry, magpie.usage(entry)), "models": sorted(models),
        "count": total, "results": items, "trend": trend, **totals,
    }
