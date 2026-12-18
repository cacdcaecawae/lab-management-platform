"""Read the gateway ledger. Only explicitly selected fields ever cross the API boundary."""
import json
from http.client import HTTPException

from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError

from core import ai_gateway, ai_service

from . import magpie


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


def period_of(params):
    period = params.get("period", "7d")
    if period not in ("today", "7d", "30d"):
        raise ValidationError("请选择今日、近 7 天或近 30 天")
    return period
