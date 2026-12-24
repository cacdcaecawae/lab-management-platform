"""Read the gateway ledger. Only explicitly selected fields ever cross the API boundary."""
import json
import math
from datetime import time
from http.client import HTTPException

from django.utils.dateparse import parse_datetime

from core import ai_gateway, ai_service

from . import magpie

OLD_MODEL = "历史模型"


def read(path, params, timeout=4):
    service = ai_service.current()
    if not magpie.configured():
        raise magpie.Unavailable()
    url = service.url + "/magpie/" + path
    try:
        with ai_gateway.exchange(url, None, "application/json", service.admin_key, service.managed,
                                 timeout, params=params) as response:
            if response.status != 200:
                raise magpie.Unavailable()
            limit = 4 * 1024**2
            raw = response.read(limit + 1)
            if len(raw) > limit:
                raise magpie.Unavailable()
            result = json.loads(raw)
    except (OSError, HTTPException, ValueError, RecursionError, ai_gateway.Unavailable):
        raise magpie.Unavailable() from None
    if not isinstance(result, dict):
        raise magpie.Unavailable()
    return result


def number(data, key):
    value = data.get(key)
    if type(value) is not int or not 0 <= value < 2**53:
        raise magpie.Unavailable()
    return value


def model_id(value):
    return isinstance(value, str) and len(value) <= 128 and ai_gateway.MODEL_ID.fullmatch(value) is not None


def tokens(data):
    return sum(number(data, key) for key in ("input", "output", "cache_read", "cache_write"))


def timestamp(value):
    if isinstance(value, str):
        try:
            parsed = parse_datetime(value)
            if parsed and parsed.tzinfo:
                return parsed
        except (OverflowError, ValueError):
            pass
    raise magpie.Unavailable()


def buckets(data, count):
    series = data.get("series")
    if not isinstance(series, list) or len(series) != count or not all(isinstance(p, dict) for p in series):
        raise magpie.Unavailable()
    times = [timestamp(point.get("time")) for point in series]
    if any(b <= a for a, b in zip(times, times[1:])):
        raise magpie.Unavailable()
    return series, times


def check_hours(times, day):
    if any(t.date() != day or t.time() != time(hour) for hour, t in enumerate(times)):
        raise magpie.Unavailable()


def totals(data, callers):
    """The callers with any use, each with its totals. Other callers never leave this function."""
    by = data.get("by")
    values = by.get("callerKey") if isinstance(by, dict) else None
    if not isinstance(values, list):
        raise magpie.Unavailable()
    found = {}
    for row in values:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise magpie.Unavailable()
        if row["id"] not in callers:
            continue
        if row["id"] in found or magpie.cost(row) is None:
            raise magpie.Unavailable()
        found[row["id"]] = {"calls": number(row, "calls"), "cost": magpie.cost(row), "tokens": tokens(row),
                            "unpriced": number(row, "unpriced")}
    return found


def points(series, caller, summary):
    # A missing caller can mean zero usage or a truncated dimension. Check the whole period.
    result = []
    for bucket in series:
        by = bucket.get("by")
        children = by.get("callerKey") if isinstance(by, dict) else None
        if not isinstance(children, dict):
            raise magpie.Unavailable()
        part = children.get(caller, {"tokens": 0, "calls": 0, "cost": 0})
        if not isinstance(part, dict) or magpie.cost(part) is None:
            raise magpie.Unavailable()
        result.append({"cost": magpie.cost(part), "tokens": number(part, "tokens"), "calls": number(part, "calls")})
    if (any(sum(p[k] for p in result) != summary[k] for k in ("tokens", "calls"))
            or not math.isclose(sum(p["cost"] for p in result), summary["cost"], abs_tol=1e-9)):
        return None
    return result
