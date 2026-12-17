import json
from contextlib import contextmanager
from io import BytesIO

import pytest

from codex_access.models import CodexGrant
from core import ai_gateway
from core.models import ModuleSettings

from .test_access import BASE, gateway, save_quota
from .test_shared import BUDGET, MODEL, site

URL = BASE + "usage/"


@pytest.fixture
def ledger(site, api, student_a, manager, gateway, monkeypatch):
    assert save_quota(api(manager), student_a, BUDGET, unified=True).data["synced"]
    caller = gateway[0]["id"]
    summary = {"id": caller, "calls": 1, "input": 1392, "output": 420, "cache_read": 4608, "cache_write": 0,
               "unpriced": 0, "cost": .0023, "name": "private"}
    row = {"callerKeyId": caller, "provider": "test", "model": "model", "t": "2026-12-17T02:03:04.500Z",
           "ms": 1110, "ttft_ms": 120, "first_text_ms": 500, "status": 200, "priced": True, "cost": .0023,
           "in": 1392, "out": 420, "cache_read": 4608, "cache_write": 0, "err": "private", "host": "private"}
    data = {"total": 1, "rows": [row], "offset": 0, "period": "7d", "by": {"callerKey": [summary]},
            "accounts": ["private"], "input": 999999}
    calls = []

    @contextmanager
    def exchange(url, body, content_type, key, managed, seconds, *, params):
        assert body is None and url.endswith("/magpie/usage/requests")
        assert key == site["admin_key"] and managed and seconds <= 4
        calls.append(params)
        response = BytesIO(json.dumps(data).encode())
        response.status = 200
        yield response

    monkeypatch.setattr(ai_gateway, "exchange", exchange)
    return data, calls


def test_own_records_only(api, ledger, gateway, student_a, student_b, manager, other_advisor, ops):
    data, calls = ledger
    client = api(student_a)
    result = client.get(URL, secure=True)
    assert result.status_code == 200 and "no-store" in result["Cache-Control"]
    assert result.data["quota"]["period"] == "week" and result.data["tokens"] == 6420
    assert result.data["cost"] == .0023 and result.data["count"] == 1
    row = result.data["results"][0]
    assert (row["first"], row["text"], row["duration"], row["input"], row["cache_read"]) == (120, 500, 1110, 1392, 4608)
    assert row["model"] == MODEL and row["ok"] and row["cost"] == .0023
    assert b"private" not in result.content and gateway[0]["id"].encode() not in result.content
    assert calls == [{"callerKey": gateway[0]["id"], "period": "7d", "via": "through", "offset": 0, "limit": 20}]
    for person in (student_b, manager, other_advisor):
        assert api(person).get(URL, secure=True).status_code == 404
    assert api(ops).get(URL, secure=True).status_code == 403
    for key in ("member", "callerKey", "group", "offset"):
        assert client.get(URL, {key: student_b.pk}, secure=True).status_code == 404
    for params in ({"period": "all"}, {"page": 0}, {"page": "-1"}, {"model": "test/other"}):
        assert client.get(URL, params, secure=True).status_code == 400
    assert len(calls) == 1
    assert save_quota(api(manager), student_a, None, unified=True).status_code == 200
    assert client.get(URL, secure=True).status_code == 404


def test_pagination_no_timing_and_unknown_price(api, ledger, student_a):
    data, calls = ledger
    row = data["rows"][0]
    row.pop("ttft_ms")
    row.pop("first_text_ms")
    row.update(cache_unknown=True, status=429, priced=False)
    data.update(period="today", total=21, offset=20)
    data["by"]["callerKey"][0]["unpriced"] = 1
    result = api(student_a).get(URL, {"period": "today", "model": MODEL, "page": 2}, secure=True)
    assert result.status_code == 200 and result.data["count"] == 21 and result.data["unpriced"] == 1
    assert calls[0]["offset"] == 20 and calls[0]["provider"] == "test" and calls[0]["model"] == "model"
    item = result.data["results"][0]
    assert not item["ok"] and all(item[k] is None for k in ("first", "text", "cost", "cache_read", "cache_write"))


def test_empty_and_module_visibility(api, ledger, student_a):
    data, calls = ledger
    data.update(total=0, rows=[], by={})
    for enabled in (["ai"], ["codex"], []):
        ModuleSettings.objects.filter(pk=1).update(enabled=enabled)
        result = api(student_a).get(URL, secure=True)
        if enabled:
            assert result.status_code == 200
            assert result.data["results"] == [] and result.data["tokens"] == 0
        else:
            assert result.status_code == 404
    assert len(calls) == 2


def test_fail_closed(api, ledger, student_a, gateway, monkeypatch):
    data, calls = ledger
    client = api(student_a)
    for part, key, value in ((data, "offset", 1), (data, "period", "all"), (data, "rows", []),
                             (data["by"]["callerKey"][0], "id", "foreign"),
                             (data["rows"][0], "callerKeyId", "foreign"), (data["rows"][0], "t", "invalid"),
                             (data["rows"][0], "out", True), (gateway[0], "name", "foreign")):
        previous = part[key]
        part[key] = value
        response = client.get(URL, secure=True)
        assert response.status_code == 503 and b"private" not in response.content
        part[key] = previous
    for field, value in (("rejected", True), ("source", "log")):
        data["rows"][0][field] = value
        assert client.get(URL, secure=True).status_code == 503
        del data["rows"][0][field]
    monkeypatch.setattr(ai_gateway, "exchange", lambda *a, **kw: (_ for _ in ()).throw(OSError("private")))
    result = client.get(URL, secure=True)
    assert result.status_code == 503 and b"private" not in result.content
    CodexGrant.objects.update(sync_pending=True)
    assert client.get(URL, secure=True).status_code == 404


def test_unified_only(api, gateway, student_a):
    assert api(student_a).get(URL, secure=True).status_code == 404


def test_caller_facet_keeps_other_callers_even_for_an_empty_result(api, ledger, student_a):
    data, _ = ledger
    other = {"id": "foreign", "calls": 25, "name": "private", "cost": 423}
    parts = data["by"]["callerKey"]
    parts.insert(0, other)
    client = api(student_a)
    response = client.get(URL, secure=True)
    assert response.status_code == 200 and response.data["tokens"] == 6420
    assert response.data["cost"] == .0023 and b"foreign" not in response.content
    data["calls"] = 26
    assert client.get(URL, secure=True).status_code == 503
    data["calls"] = 1
    parts.append(parts[-1])
    assert client.get(URL, secure=True).status_code == 503
    data.update(total=0, calls=0, rows=[], by={"callerKey": [other]})
    empty = client.get(URL, secure=True)
    assert empty.status_code == 200 and empty.data["count"] == empty.data["tokens"] == 0
    assert not empty.data["results"] and b"private" not in empty.content
