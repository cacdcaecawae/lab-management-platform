import json
from contextlib import contextmanager
from datetime import datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

import pytest

from codex_access import dashboard
from codex_access.models import CodexGrant
from core import ai_gateway
from core.models import ModuleSettings

from .test_access import BASE, gateway, save_quota
from .test_shared import BUDGET, MODEL, site

URL = BASE + "usage/"


@pytest.fixture
def ledger(site, api, student_a, manager, gateway, monkeypatch):
    assert save_quota(api(manager), student_a, BUDGET).data["synced"]
    caller = gateway[0]["id"]
    summary = {"id": caller, "calls": 1, "input": 1392, "output": 420, "cache_read": 4608, "cache_write": 0,
               "unpriced": 0, "cost": .0023, "name": "private"}
    row = {"callerKeyId": caller, "provider": "test", "model": "model", "t": "2026-12-17T02:03:04.500Z",
           "ms": 1110, "ttft_ms": 120, "first_text_ms": 500, "status": 200, "priced": True, "cost": .0023,
           "in": 1392, "out": 420, "cache_read": 4608, "cache_write": 0, "err": "private", "host": "private",
           "effort": "xhigh", "session": "phase-web-3", "tier_sent": "priority"}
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
    assert row["fast"] is True and b"priority" not in result.content
    assert row["effort"] == "xhigh" and row["web"] and b"phase-web" not in result.content
    assert b"private" not in result.content and gateway[0]["id"].encode() not in result.content
    assert calls == [{"callerKey": gateway[0]["id"], "period": "7d", "via": "through", "offset": 0, "limit": 20}]
    for person in (student_b, manager):
        unused = api(person).get(URL, secure=True).data
        assert unused["count"] == 0 and unused["results"] == [] and unused["cost"] == 0
        assert unused["quota"] == {"period": "month", "amount": 10, "used": 0, "reset": None}
    assert api(other_advisor).get(URL, secure=True).status_code == 404
    assert api(ops).get(URL, secure=True).status_code == 403
    for key in ("member", "callerKey", "group", "offset"):
        assert client.get(URL, {key: student_b.pk}, secure=True).status_code == 404
    for params in ({"period": "all"}, {"page": 0}, {"page": "-1"}, {"model": "bad model"}):
        assert client.get(URL, params, secure=True).status_code == 400
    assert len(calls) == 1
    assert save_quota(api(manager), student_a, None).status_code == 200
    assert client.get(URL, secure=True).status_code == 404


def test_only_own_ledger_models_after_catalog_change(api, ledger, student_a):
    data, calls = ledger
    data["rows"][0]["model"] = "new"
    data["by"]["modelAt"] = [{"id": "test/new", "calls": 1}, {"id": "other/private", "calls": 2}]
    student = api(student_a)
    response = student.get(URL, secure=True)
    assert response.data["models"] == ["test/new"] and response.data["results"][0]["model"] == "test/new"
    response = student.get(URL, {"model": "test/new"}, secure=True)
    assert response.status_code == 200 and calls[-1]["model"] == "new"
    assert response.data["models"] == ["test/new"]
    data["rows"][0]["model"] = "other"
    assert student.get(URL, {"model": "test/new"}, secure=True).status_code == 503


def test_models_across_verified_pages(api, ledger, student_a):
    data, _ = ledger
    data.update(total=21, offset=20, calls=21)
    data["by"]["callerKey"][0]["calls"] = 21
    data["by"]["modelAt"] = [{"id": MODEL, "calls": 1}, {"id": "test/new", "calls": 20}]
    student = api(student_a)
    response = student.get(URL, {"page": 2}, secure=True)
    assert response.data["models"] == [MODEL, "test/new"]
    data["by"]["modelAt"].append({"id": "other/private", "calls": 2})
    assert student.get(URL, {"page": 2}, secure=True).data["models"] == [MODEL]


@pytest.mark.parametrize("period, buckets, last", [("today", 24, 2), ("7d", 7, 6), ("30d", 30, 29)])
def test_filtered_trend_matches_overview_even_on_page_two(api, ledger, student_a, monkeypatch, period, buckets, last):
    data, calls = ledger
    start = datetime.fromisoformat("2026-01-01T00:00:00+08:00")
    monkeypatch.setattr("codex_access.ledger.timezone", SimpleNamespace(now=lambda: start + timedelta(hours=2)))
    delta = timedelta(hours=1) if period == "today" else timedelta(days=1)
    summary = data["by"]["callerKey"][0]
    caller = summary["id"]
    summary.update(calls=21, cost=.0043, input=1472)
    data.update(period=period, total=21, offset=20, calls=21)
    data["series"] = [
        {"time": (start + i * delta).isoformat(), "by": {"callerKey": {"foreign": {"cost": 999, "tokens": 100}}}}
        for i in range(buckets)
    ]
    first = {"calls": 20, "cost": .002, "tokens": 80}
    final = {"calls": 1, "cost": .0023, "tokens": 6420}
    data["series"][0]["by"]["callerKey"][caller] = {**first, "name": "private"}
    data["series"][last]["by"]["callerKey"][caller] = final
    result = api(student_a).get(URL, {"page": 2, "period": period, "model": MODEL}, secure=True)
    assert calls == [{"callerKey": caller, "period": period, "provider": "test", "model": "model",
                      "via": "through", "limit": 20, "offset": 20}]
    assert result.status_code == 200 and result.data["tokens"] == 6500
    assert b"foreign" not in result.content and b"private" not in result.content and caller.encode() not in result.content
    trend = result.data["trend"]
    assert trend["points"] == [first] + [{"calls": 0, "cost": 0, "tokens": 0}] * (last - 1) + [final]
    assert trend["labels"] == [f"{i:02d}:00" if period == "today" else f"01/{i + 1:02d}" for i in range(last + 1)]
    overview = dashboard.trends(period, {caller: SimpleNamespace(member_id=student_a.pk, member=student_a)})
    assert trend == {"labels": overview["labels"], "points": overview["members"][0]["points"]}


def test_retry_on_another_account_keeps_trend_and_models(api, ledger, student_a):
    # Magpie lists a try handed on to another account as a row, but counts it in neither `calls` nor the series.
    data, _ = ledger
    summary = data["by"]["callerKey"][0]
    data.update(total=21, offset=20, calls=19)
    summary["calls"] = 19
    data["by"]["modelAt"] = [{"id": "test/new", "calls": 19}, {"id": MODEL, "calls": 0}]
    data["series"] = [{"time": f"2026-01-0{i}T00:00:00Z", "by": {"callerKey": {}}} for i in range(1, 8)]
    point = {"tokens": 6420, "calls": 19, "cost": .0023}
    data["series"][6]["by"]["callerKey"][summary["id"]] = point
    result = api(student_a).get(URL, {"page": 2}, secure=True)
    assert result.status_code == 200 and result.data["count"] == 21
    assert result.data["trend"]["points"] == [{"calls": 0, "cost": 0, "tokens": 0}] * 6 + [point]
    assert result.data["models"] == sorted([MODEL, "test/new"])


def test_unverified_trend_keeps_records_without_inventing_zeros(api, ledger, student_a):
    data, _ = ledger
    caller = data["by"]["callerKey"][0]["id"]
    empty = [{"time": f"2026-01-0{i}T00:00:00Z", "by": {"callerKey": {}}} for i in range(1, 8)]
    point = {"tokens": 6420, "calls": 1, "cost": .0023}
    client = api(student_a)
    for invalid in (None, empty[:-1], empty[::-1], empty, [{"time": empty[0]["time"]}, *empty[1:]]):
        data["series"] = invalid
        result = client.get(URL, secure=True)
        assert result.status_code == 200 and result.data["trend"] is None
        assert result.data["tokens"] == 6420 and len(result.data["results"]) == 1
    data["series"] = empty
    for bad in ({"calls": 0}, {"tokens": 6419}, {"cost": .003}, {"cost": None}):
        empty[0]["by"]["callerKey"] = {"foreign": point, caller: {**point, **bad}}
        assert client.get(URL, secure=True).data["trend"] is None


def test_pagination_no_timing_and_unknown_price(api, ledger, student_a):
    data, calls = ledger
    row = data["rows"][0]
    row.pop("ttft_ms")
    row.pop("first_text_ms")
    row.update(tier_sent="default", cache_unknown=True, status=429, priced=False, effort="Extra High")
    row.pop("session")
    data.update(period="today", total=21, offset=20)
    data["by"]["callerKey"][0]["unpriced"] = 1
    result = api(student_a).get(URL, {"period": "today", "model": MODEL, "page": 2}, secure=True)
    assert result.status_code == 200 and result.data["count"] == 21 and result.data["unpriced"] == 1
    assert calls[0]["offset"] == 20 and calls[0]["provider"] == "test" and calls[0]["model"] == "model"
    item = result.data["results"][0]
    assert not item["ok"] and all(item[k] is None for k in ("first", "text", "cost", "cache_read", "cache_write", "effort"))
    assert item["web"] is False and item["fast"] is False


def test_empty_and_module_visibility(api, ledger, student_a):
    data, calls = ledger
    data.update(total=0, rows=[], by={})
    for enabled in (["ai"], ["codex"], []):
        ModuleSettings.objects.filter(pk=1).update(enabled=enabled)
        result = api(student_a).get(URL, secure=True)
        if enabled:
            assert result.status_code == 200
            assert result.data["results"] == [] and result.data["tokens"] == 0 and result.data["trend"] is None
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


def test_paused_member_has_no_usage(api, gateway, student_a, manager):
    assert save_quota(api(manager), student_a, None).data["synced"]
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
