from rest_framework.exceptions import NotFound, ValidationError

from core import ai_service
from core.params import plain_int

from . import magpie, shared
from .ledger import number, period_of, read, timestamp, tokens

PAGE_SIZE = 20


def record(row, caller, models):
    if not isinstance(row, dict) or row.get("callerKeyId") != caller:
        raise magpie.Unavailable()
    name = f'{row.get("provider")}/{row.get("model")}'
    if name not in models:
        name = row.get("req") if row.get("req") in models else "历史模型"
    # Magpie splits cached tokens out of input. A provider which withholds cache data is not a cache miss.
    unknown = row.get("cache_unknown")
    return {
        "time": timestamp(row.get("t")), "model": name, "ok": 200 <= number(row, "status") < 300,
        "duration": number(row, "ms"),
        "first": number(row, "ttft_ms") if row.get("ttft_ms") else None,
        "text": number(row, "first_text_ms") if row.get("first_text_ms") else None,
        "input": number(row, "in"), "output": number(row, "out"),
        "cache_read": None if unknown else number(row, "cache_read"),
        "cache_write": None if unknown else number(row, "cache_write"),
        "cost": magpie.cost(row) if row.get("priced") is True else None,
    }


def personal(user, params):
    if set(params) - {"period", "model", "page"}:
        raise NotFound()
    period = period_of(params)
    page = plain_int(params.get("page", "1"), digits=8)
    models = ai_service.current().allowed_models(user.group_id)
    model = params.get("model")
    if not page or (model and model not in models):
        raise ValidationError("请核对页码和模型")
    grant = shared.active(user).first()
    if not grant or not grant.caller or not grant.quota_period:
        raise NotFound()
    entry = magpie.confirmed_caller(grant, magpie.request())
    if not entry:
        raise magpie.Unavailable()
    offset = (page - 1) * PAGE_SIZE
    query = {"callerKey": grant.caller, "period": period, "via": "gateway", "limit": PAGE_SIZE, "offset": offset}
    if model:
        provider, _, name = model.partition("/")
        query.update(provider=provider, model=name)
    data = read("usage/requests", query)
    rows, by = data.get("rows"), data.get("by")
    total = number(data, "total")
    if (data.get("period") != period or number(data, "offset") != offset or not isinstance(rows, list)
            or len(rows) != max(0, min(PAGE_SIZE, total - offset)) or not isinstance(by, dict)):
        raise magpie.Unavailable()
    parts = by.get("callerKey")
    # Even a page with no rows may contain a summary. Never forward an unfiltered total.
    if total:
        if (not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict)
                or parts[0].get("id") != grant.caller):
            raise magpie.Unavailable()
        summary = parts[0]
    elif parts:
        raise magpie.Unavailable()
    else:
        summary = None
    items = [record(row, grant.caller, models) for row in rows]
    if not shared.active(user).filter(pk=grant.pk, identity=grant.identity, caller=grant.caller).exists():
        raise NotFound()
    return {
        "quota": magpie.quota(grant, entry, magpie.usage(entry, unified=True)), "models": models,
        "count": total, "results": items,
        "tokens": tokens(summary) if summary else 0,
        "cost": magpie.cost(summary) if summary else 0,
        "unpriced": number(summary, "unpriced") if summary else 0,
    }
