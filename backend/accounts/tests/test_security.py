import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import Mock

import pytest
from django.contrib import admin
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.db import connections
from django.utils import timezone

from accounts import captcha, email_codes, security_email, sign_in
from accounts.models import LoginEvent, User
from conftest import PASSWORD, enable_mail

pytestmark = pytest.mark.django_db
SECURITY = "/api/auth/security/"
EMAIL = SECURITY + "email/"
REVOKE = SECURITY + "logout/"
ME, LOGIN = "/api/auth/me/", "/api/auth/login/"
OLD, NEW = "legacy@example.edu", "new@example.edu"


def code(message):
    return re.search(r"\n(\d{6})\n", message.body).group(1)


def post(client, url, **body):
    return client.post(url, body, format="json")


def begin(client, password=PASSWORD, **extra):
    return post(client, LOGIN, username="s_a", password=password, **extra)


def start(client, address, password=PASSWORD):
    return post(client, EMAIL, step="start", email=address, password=password)


def confirm(client, address, pin):
    return post(client, EMAIL, step="new", email=address, code=pin)


@pytest.fixture
def legacy(student_a):
    student_a.email = OLD
    student_a.save()
    return student_a


@pytest.fixture
def verified(legacy, settings):
    enable_mail()
    settings.LOGIN_ALERTS_ENABLED = True
    legacy.email_verified_at = timezone.now()
    legacy.save()
    return legacy


def test_upgrade_keeps_old_email_but_closes_all_editors(api, legacy, manager, ops):
    browser = api()
    assert begin(browser).status_code == 200
    info = browser.get(SECURITY).data
    assert info["email"] == OLD and not info["verified"] and not info["mail_enabled"]
    for client, url in [(browser, ME), (api(manager), f"/api/members/{legacy.pk}/"),
                        (api(ops), f"/api/system/accounts/{legacy.pk}/")]:
        for address in (NEW, ""):
            r = client.patch(url, {"email": address}, format="json")
            assert r.status_code == 400 and "email" in r.data["errors"]
        assert client.patch(url, {"email": OLD}, format="json").status_code == 200
    assert "email" in admin.site._registry[User].get_readonly_fields(None, legacy)
    assert start(browser, NEW).status_code == 409
    assert browser.get(ME).data["email"] == OLD


def test_verify_or_bind_clears_only_email_prompt(api, student_a, mailoutbox):
    assert not api(student_a).get(ME).data["needs_email"]
    enable_mail()
    client = api()
    assert begin(client).data["needs_email"]
    assert client.get(SECURITY).data["email"] == ""
    assert client.get(ME).data["needs_email"]
    assert start(client, NEW, "bad").status_code == 400 and not mailoutbox
    assert start(client, NEW).data == {"step": "new"}
    assert start(client, OLD).status_code == 429
    assert client.get(SECURITY).data["email"] == ""
    assert confirm(client, NEW, code(mailoutbox[0])).status_code == 204
    assert client.get(SECURITY).data["verified"]
    me = client.get(ME).data
    assert me["email"] == NEW and not me["needs_email"] and not me["two_factor_enabled"]
    assert start(client, NEW).status_code == 400


def test_change_notifies_old_address_without_disclosing_new(api, legacy, student_b, mailoutbox,
                                                            django_capture_on_commit_callbacks):
    enable_mail()
    mine, elsewhere = api(legacy), api(legacy)
    assert mine.get(ME).data["needs_email"]
    assert start(mine, NEW).data == {"step": "new"}
    assert len(mailoutbox) == 1 and mailoutbox[0].to == [NEW]
    new = code(mailoutbox[0])
    assert confirm(elsewhere, NEW, new).status_code == 400
    assert confirm(mine, "third@example.edu", new).status_code == 400
    assert confirm(api(student_b), NEW, new).status_code == 400
    assert mine.get(ME).data["email"] == OLD and elsewhere.get(ME).status_code == 200
    with django_capture_on_commit_callbacks(execute=True):
        assert confirm(mine, NEW, new).status_code == 204
    notification = mailoutbox[-1]
    assert notification.to == [OLD] and "已更换" in notification.subject
    assert NEW not in notification.body and legacy.username not in notification.body
    assert mine.get(ME).data["email"] == NEW and not mine.get(ME).data["needs_email"]
    assert elsewhere.get(ME).status_code == 403
    assert confirm(mine, NEW, new).status_code == 400


def test_failed_send_wrong_code_and_stale_credentials(api, legacy, mailoutbox, monkeypatch):
    enable_mail()
    client = api(legacy)
    with monkeypatch.context() as patch:
        patch.setattr(security_email.mail, "send_quietly", lambda *a, **k: False)
        assert start(client, NEW).status_code == 502
    assert start(client, OLD).data == {"step": "new"}
    pin = code(mailoutbox[0])
    wrong = "000000" if pin != "000000" else "111111"
    for _ in range(email_codes.TRIES):
        assert confirm(client, OLD, wrong).status_code == 400
    assert confirm(client, OLD, pin).status_code == 400
    assert not client.get(SECURITY).data["verified"]
    cache.clear()
    assert start(client, OLD).status_code == 200
    pin = code(mailoutbox[-1])
    assert post(client, "/api/auth/password/", old_password=PASSWORD, new_password="MyNew-2026-pass!").status_code == 204
    assert confirm(client, OLD, pin).status_code == 400
    assert start(client, OLD, "MyNew-2026-pass!").status_code == 429
    cache.clear()  # after the resend cooldown
    assert start(client, OLD, "MyNew-2026-pass!").status_code == 200
    assert confirm(client, OLD, code(mailoutbox[-1])).status_code == 204
    assert client.get(SECURITY).data["verified"]


def test_first_success_alert_per_account_and_browser(api, verified, student_b, mailoutbox,
                                                    django_capture_on_commit_callbacks):
    student_b.email, student_b.email_verified_at = NEW, timezone.now()
    student_b.save()
    browser = api()
    browser.defaults["HTTP_USER_AGENT"] = "Chrome/101 Windows"
    with django_capture_on_commit_callbacks(execute=True):
        assert begin(browser, "wrong").status_code == 403
        assert not mailoutbox
        response = begin(browser)
        assert response.status_code == 200
        name = next(k for k in response.cookies if k.startswith("phase_seen_"))
        cookie = response.cookies[name]
        assert cookie["httponly"] and cookie["samesite"] == "Lax"
        assert cookie["max-age"] == 365 * 86400 and cookie["path"] == "/api/auth/login/"
        assert browser.post("/api/auth/logout/").status_code == 204
        assert begin(browser).status_code == 200
        assert post(browser, LOGIN, username="s_b", password=PASSWORD).status_code == 200
        assert begin(api()).status_code == 200
        browser.cookies[name] = "invalid"
        assert begin(browser).status_code == 200
    assert [m.to for m in mailoutbox] == [[OLD], [NEW], [OLD], [OLD]]
    assert "Chrome · Windows" in mailoutbox[0].body and "127.0.0.1" in mailoutbox[0].body


def test_unverified_or_disabled_mail_never_blocks_login(api, legacy, settings, mailoutbox,
                                                      django_capture_on_commit_callbacks):
    enable_mail()
    with django_capture_on_commit_callbacks(execute=True):
        assert begin(api()).status_code == 200
        legacy.email_verified_at = timezone.now()
        legacy.save()
        settings.LOGIN_ALERTS_ENABLED = False
        assert begin(api()).status_code == 200
    assert not mailoutbox


def test_login_sends_notices_only_after_the_response(verified, rf, monkeypatch):
    notify = Mock()
    monkeypatch.setattr(sign_in.two_factor, "notify", notify)
    response = sign_in.LoginResponse(rf.post(LOGIN), verified, recovered=True)
    assert response.status_code == 200 and response.cookies and not notify.called
    response.close()
    assert [call.args[1] for call in notify.call_args_list] == ["已使用恢复码登录", "新设备登录提醒"]


def test_mail_failure_does_not_block_login(api, verified, monkeypatch, django_capture_on_commit_callbacks):
    failed = Mock(side_effect=TimeoutError)
    monkeypatch.setattr(security_email.mail, "send", failed)
    browser = api()
    with django_capture_on_commit_callbacks(execute=True):
        assert begin(browser).status_code == 200
    failed.assert_called_once()
    assert browser.get(ME).status_code == 200


def test_only_active_sessions_in_device_list(api, student_a):
    current, expired = api(student_a), api(student_a)
    Session.objects.filter(pk=expired.session.session_key).update(expire_date=timezone.now())
    rows = current.get(SECURITY).data["devices"]
    assert len(rows) == 1 and rows[0]["current"]
    assert set(rows[0]) == {"id", "name", "signed_in_at", "current"}


def test_device_isolation_and_history_scope(api, student_a, student_b, settings):
    mine, tab, theirs = api(student_a), api(student_a), api(student_b)
    remote = next(row for row in theirs.get(SECURITY).data["devices"] if row["current"])
    assert post(mine, REVOKE, device=str(remote["id"])).status_code == 404
    assert post(mine, REVOKE).status_code == 400
    assert post(mine, REVOKE, all_others=True).status_code == 204
    assert tab.get(ME).status_code == 403
    assert mine.get(ME).status_code == theirs.get(ME).status_code == 200
    for user, days in [(student_a, 0), (student_a, 181), (student_b, 0)]:
        LoginEvent.objects.create(user=user, at=timezone.now()-timedelta(days=days), outcome="failed")
    settings.LOGIN_AUDIT_ENABLED = False
    assert not mine.get(SECURITY).data["history"]
    settings.LOGIN_AUDIT_ENABLED = True
    assert len(mine.get(SECURITY).data["history"]) == 1
    assert api().get(SECURITY).status_code == 403
    student_b.must_change_password = True
    student_b.save()
    assert theirs.get(SECURITY).data["code"] == "password_change_required"


def test_logout_and_suspension_do_not_leave_reusable_devices(api, verified, manager):
    normal = api(verified)
    normal.post("/api/auth/logout/")
    assert not verified.web_devices.exists()
    client = api()
    assert begin(client).status_code == 200
    operator = api(manager)
    url = f"/api/members/{verified.pk}/"
    assert operator.patch(url, {"is_active": False}, format="json").status_code == 200
    assert operator.patch(url, {"is_active": True}, format="json").status_code == 200
    assert client.get(ME).status_code == 403
    assert not verified.web_devices.exists()
    cache.clear()
    assert begin(client).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_concurrent_confirmations_change_the_mailbox_once(api, legacy, mailoutbox):
    enable_mail()
    first = api(legacy)
    assert start(first, NEW).data["step"] == "new"
    pin = code(mailoutbox[0])
    barrier = Barrier(2, timeout=10)

    def complete(_):
        client = api()
        client.cookies.update(first.cookies)
        try:
            barrier.wait()
            return confirm(client, NEW, pin).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(complete, range(2))) == [204, 400]
    legacy.refresh_from_db()
    assert legacy.email == NEW and len(mailoutbox) == 2


def test_only_failures_trigger_a_managed_challenge(api, student_a, settings, monkeypatch):
    settings.TURNSTILE_SITE_KEY, settings.TURNSTILE_SECRET_KEY = "public", "private"
    server = Mock()
    monkeypatch.setattr(captcha.http.client, "HTTPSConnection", Mock(return_value=server))
    client = api()
    for _ in range(2):
        assert begin(client, "wrong").data["code"] == "invalid_credentials"
    challenge = begin(client, "wrong")
    assert challenge.data["code"] == "captcha_required" and challenge.data["site_key"] == "public"
    assert b"private" not in challenge.content
    assert begin(client).data["code"] == "captcha_required"
    server.request.assert_not_called()
    server.getresponse.return_value.status = 200
    server.getresponse.return_value.read.return_value = b'{"success":true,"hostname":"testserver","action":"login"}'
    assert begin(client, captcha="opaque").status_code == 200
    assert "response=opaque" in server.request.call_args.args[2]


def test_wrong_hostname_action_or_unavailable_provider_no_session(api, student_a, settings, monkeypatch):
    settings.TURNSTILE_SITE_KEY, settings.TURNSTILE_SECRET_KEY = "public", "private"
    server = Mock()
    monkeypatch.setattr(captcha.http.client, "HTTPSConnection", Mock(return_value=server))
    server.getresponse.return_value.status = 200
    server.getresponse.return_value.read.side_effect = [
        b'{"success":true,"hostname":"elsewhere","action":"login"}',
        b'{"success":true,"hostname":"testserver","action":"signup"}', TimeoutError(),
    ]
    client = api()
    monkeypatch.setattr(captcha, "required", lambda _: True)
    for _ in range(3):
        assert begin(client, captcha="opaque").data["code"] == "captcha_required"
        assert client.get(ME).status_code == 403
