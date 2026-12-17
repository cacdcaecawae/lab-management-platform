from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from rest_framework.exceptions import ValidationError

from codex_access import ledger, magpie
from core import ai_gateway, ai_service


def test_query_only_from_backend(monkeypatch):
    connection = Mock()
    connection.getresponse.return_value = nullcontext()
    monkeypatch.setattr(ai_gateway, "HTTPConnection", lambda *a, **kw: connection)
    query = {"model": "m&callerKey=other", "callerKey": "one", "via": "gateway"}
    url = ai_service.LOCAL + "/magpie/usage/requests"
    with ai_gateway.exchange(url, None, "application/json", managed=True, params=query):
        pass
    path = urlsplit(connection.request.call_args.args[1])
    assert path.path == "/v1/magpie/usage/requests"
    assert parse_qs(path.query) == {k: [v] for k, v in query.items()}
    with pytest.raises(ai_gateway.Unavailable):
        with ai_gateway.exchange(url + "?callerKey=two", None, "application/json", managed=True):
            pass


def test_malformed_or_oversized_gateway_data(monkeypatch):
    monkeypatch.setattr(magpie, "configured", lambda: True)
    service = SimpleNamespace(unified=True, codex_url=ai_service.LOCAL, admin_key="", managed=True)
    monkeypatch.setattr(ai_service, "current", lambda: service)
    response = Mock(status=200)
    monkeypatch.setattr(ai_gateway, "exchange", lambda *a, **kw: nullcontext(response))
    for raw in (b"not json", b'[]', b'{}' + b' ' * (4 * 1024**2)):
        response.read.return_value = raw
        with pytest.raises(magpie.Unavailable):
            ledger.read("usage/requests", {})
    with pytest.raises(ValidationError):
        ledger.period_of({"period": "all"})
    with pytest.raises(magpie.Unavailable):
        ledger.tokens({"input": 1, "output": 0, "cache_write": 0})
    assert ledger.tokens({"input": 1, "output": 2, "cache_read": 3, "cache_write": 4}) == 10
