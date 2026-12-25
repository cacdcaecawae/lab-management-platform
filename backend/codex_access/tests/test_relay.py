from contextlib import ExitStack, closing, contextmanager
from io import BytesIO
from unittest.mock import Mock, patch

import pytest

from codex_access import magpie, views
from core import ai_gateway

from .site import update_ai
from .test_access import BASE, gateway, issue

pytestmark = pytest.mark.django_db(transaction=True)  # Response.close sends request_finished.


@pytest.fixture
def relay(api, gateway, student_a, rf, monkeypatch):
    update_ai(url="https://gateway.invalid/v1")
    key = issue(api(student_a)).data["key"]

    @contextmanager
    def exchange(*args):
        if mode == "connect":
            raise TimeoutError
        with BytesIO(b"reply") as stream:
            streams.append(stream)
            stream.status = 503 if mode == "status" else 200
            stream.getheader = lambda *_: "text/html" if mode == "mime" else "text/event-stream"
            if mode == "read":
                stream.read1 = Mock(side_effect=TimeoutError)
            yield stream

    streams = []
    mode = "ok"
    monkeypatch.setattr(ai_gateway, "exchange", exchange)
    with ExitStack() as stack:
        def open_stream(failure="ok"):
            nonlocal mode
            mode = failure
            request = rf.post(BASE + "relay/responses/", {}, content_type="application/json", secure=True,
                              HTTP_AUTHORIZATION="Bearer " + key)
            return stack.enter_context(closing(views.relay(request, "responses")))

        yield open_stream, streams


def test_capacity_includes_unread_and_partial_streams(relay):
    submit, streams = relay
    unread, partial, full, last = [submit() for _ in range(4)]
    assert [r.status_code for r in (unread, partial, full, last)] == [200] * 4
    assert next(iter(partial)) == b"reply"
    with patch.object(magpie, "pool_allows", wraps=magpie.pool_allows) as check:
        busy = submit()
        assert busy.status_code == 429 and int(busy["Retry-After"]) > 0
        check.assert_not_called()
    assert len(streams) == 4
    unread.close()
    partial.close()
    assert b"".join(full) == b"reply"
    assert all(s.closed for s in streams[:3]) and not streams[3].closed
    assert [submit().status_code for _ in range(4)] == [200, 200, 200, 429]


def test_failed_relays_leave_capacity_available(relay):
    submit, streams = relay
    with patch.object(magpie, "pool_allows", return_value=False):
        assert submit().status_code == 403
    assert submit("connect").status_code == 502
    assert submit("status").status_code == 503
    assert submit("mime").status_code == 502
    assert b"".join(submit("read")) == b""
    assert all(s.closed for s in streams)
    assert [submit().status_code for _ in range(4)] == [200] * 4
