from datetime import timedelta

import pytest
from django.utils import timezone

from codex_access import ledger
from codex_access.pool import allowance
from core.models import ModuleSettings

from .test_access import gateway
from .test_shared import MODEL, MODELS, SERVICE, catalog, site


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
