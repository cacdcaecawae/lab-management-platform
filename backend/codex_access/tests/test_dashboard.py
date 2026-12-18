from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from codex_access import dashboard, ledger, magpie
from codex_access.pool import allowance
from core.models import ModuleSettings

from .test_access import BASE, gateway, save_quota
from .test_shared import BUDGET, MODEL, MODELS, SERVICE, catalog, site

URL = BASE + "dashboard/"


def usage(key, calls):
    return {"id": key, "name": "private", "calls": calls, "input": 7*calls, "output": calls,
            "cache_read": 2*calls, "cache_write": 0, "unpriced": 0, "cost": calls / 10}


def fixture(n, period, keep):
    parts = [usage(str(i), i+1) for i in range(n)]
    by = {row["id"]: {"tokens": row["calls"] * 10, "cost": row["cost"], "calls": row["calls"]} for row in parts[:keep]}
    length = {"today": 24, "7d": 7, "30d": 30}[period]
    return {"period": period, "by": {"callerKey": parts, "modelAt": [{"id": MODEL}]},
            "series": [{"time": f"2026-01-{i+1:02d}T00:00:00Z", "by": {"callerKey": {} if i else by}}
                       for i in range(length)]}


def test_large_group_fills_missing_series_without_foreign_caller(monkeypatch):
    def read(path, params, timeout):
        assert path == "usage/requests" and params["via"] == "through" and params["limit"] == 1
        full = fixture(31, params["period"], 24)
        if "callerKey" in params:
            key = params["callerKey"]
            assert key != "30"
            calls = int(key) + 1
            full["series"][0]["by"]["callerKey"] = {key: {"tokens": 10*calls, "calls": calls, "cost": calls/10}}
        return full

    monkeypatch.setattr(ledger, "read", read)
    members = {str(i): SimpleNamespace(member_id=i, member=SimpleNamespace(display_name=str(i))) for i in range(30)}
    data = dashboard.trends("30d", members)
    assert len(data["members"]) == len(data["labels"]) == 30
    assert sum(m["points"][0]["tokens"] for m in data["members"]) == 4650
    assert data["models"][0]["tokens"] == 4650
    assert data["models"][0]["calls"] == 465


def test_incomplete_supplement_is_not_zero(monkeypatch):
    def read(path, params, timeout):
        if "callerKey" in params or "model" in params:
            raise magpie.Unavailable()
        return fixture(2, params["period"], 1)
    monkeypatch.setattr(ledger, "read", read)
    result = dashboard.trends("7d", {"1": SimpleNamespace(member_id=3, member=SimpleNamespace(display_name="学生"))})
    assert result["members"][0]["points"] is None
    assert result["members"][0]["tokens"] == 20 and result["models"] is None


def test_supervisor_scope_and_cache(api, site, gateway, manager, advisor, student_a, other_manager, ops, monkeypatch):
    calls = []
    def read(path, params, timeout):
        calls.append((path, params))
        if path == "accounts":
            assert params == {"models": 1}
            return {"data": []}
        if path == "quotas":
            assert params == {"kept": 1, "holds": 0}
            return {"data": []}
        assert path == "usage/requests"
        result = fixture(2, params["period"], 2)
        result["by"]["callerKey"][0]["id"] = gateway[0]["id"]
        by = result["series"][0]["by"]["callerKey"]
        by[gateway[0]["id"]] = by.pop("0")
        result.update(rows=[{"err": "private"}], total=3)
        return result

    monkeypatch.setattr(ledger, "read", read)
    dashboard.cache.clear()
    admin = api(manager)
    assert save_quota(admin, student_a, BUDGET).data["synced"]
    assert api(student_a).get(URL, secure=True).status_code == 403
    assert api(other_manager).get(URL, secure=True).status_code == 404
    assert api(ops).get(URL, secure=True).status_code == 403
    assert admin.get(URL, {"period": "wrong"}, secure=True).status_code == 400
    assert admin.get(URL, {"callerKey": "other"}, secure=True).status_code == 404
    assert not calls
    data = api(advisor).get(URL, secure=True)
    assert data.status_code == 200 and "no-store" in data["Cache-Control"]
    assert b"private" not in data.content and gateway[0]["id"].encode() not in data.content
    assert data.data["spend"]["month"]["cost"] == .5
    rows = data.data["trend"]["members"]
    assert len(rows) == 1 and rows[0]["id"] == student_a.pk
    assert rows[0]["tokens"] == 10 and rows[0]["points"][0]["calls"] == 1
    assert len(calls) == 4
    assert admin.get(URL, secure=True).data == data.data and len(calls) == 4
    assert save_quota(admin, student_a, None).status_code == 200
    assert admin.get(URL, secure=True).status_code == 200 and len(calls) == 8
    ModuleSettings.objects.filter(pk=1).update(enabled=[])
    assert admin.get(URL, secure=True).status_code == 404


def test_pool_matches_pins_and_models_and_never_forces_refresh(site, monkeypatch):
    snapshot = {"accountGroups": [{"id": "a", "name": "Demo", "accounts": ["test/one", "test/two"]}],
                "accountNames": {"test/one": "private", "test/two": "private"}}
    now = timezone.now()
    windows = [
        {"name": "5 hours", "used": 45, "resetsAt": (now + timedelta(hours=3.5)).isoformat()},
        {"name": "Weekly", "used": 23, "resetsAt": (now + timedelta(days=9)).isoformat()},
    ]
    quota = {"pin": "test/one", "provider": "test", "user": "private", "windows": windows}
    def read(path, params, timeout):
        if path == "accounts":
            return {"data": [{"provider": "test", "pin": "test/"+key, "user": "private", "label": "private",
                              "on": True, "plan": "plus", "models": [model]}
                             for key, model in [("one", "model"), ("two", "different"), ("else", "model")]]}
        assert path == "quotas" and params == {"kept": 1, "holds": 0}
        return {"data": [quota]}
    monkeypatch.setattr(ledger, "read", read)
    rows = allowance(snapshot, [MODEL])
    assert len(rows) == 1 and "private" not in str(rows) and "test/one" not in str(rows)
    assert rows[0]["short"]["elapsed"] == pytest.approx(30, abs=.1)
    assert rows[0]["week"]["elapsed"] is None
    windows[0]["used"] = 100
    assert allowance(snapshot, [MODEL])[0]["state"] == "spent"
    windows[0]["credits"] = True
    assert allowance(snapshot, [MODEL])[0]["state"] == "ready"
    windows[0].update(notReadSince=now.isoformat(), used=0)
    stale = allowance(snapshot, [MODEL])[0]
    assert stale["state"] == "stale" and stale["short"] is None
    quota["pin"] = "test/other"
    assert allowance(snapshot, [MODEL])[0]["state"] == "unknown"


def test_dashboard_has_no_second_model_policy(site, api, manager, ops, monkeypatch):
    catalog(monkeypatch, MODEL, "test/small")
    panel = api(ops).put(SERVICE, {**site, "revision": 1, "sync_catalog": True}, format="json", secure=True)
    assert panel.data["options"]["models"] == [MODEL, "test/small"]
    admin = api(manager)
    assert admin.get(MODELS, secure=True).status_code == 404
    assert admin.put(MODELS, {"selected": [MODEL]}, format="json", secure=True).status_code == 404
    assert "group_models" not in ModuleSettings.objects.get().ai


def test_model_distribution_uses_live_records_for_own_group_only(monkeypatch):
    def read(path, params, timeout):
        reply = fixture(2, params["period"], 2)
        reply["by"]["modelAt"] = [{"id": "test/new"}, {"id": "other/private"}]
        if params.get("provider") == "other":
            reply["by"]["callerKey"].pop(0)
        return reply

    monkeypatch.setattr(ledger, "read", read)
    members = {"0": SimpleNamespace(member_id=1, member=SimpleNamespace(display_name="学生"))}
    rows = dashboard.trends("7d", members)["models"]
    assert len(rows) == 1 and rows[0]["model"] == "test/new" and rows[0]["calls"] == 1
