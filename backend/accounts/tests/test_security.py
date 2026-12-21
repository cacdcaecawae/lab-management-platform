import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import Mock

import pytest
from django.contrib import admin
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import captcha, devices, email_codes, security_email
from accounts.models import LoginEvent, User, WebDevice
from conftest import PASSWORD, enable_mail
from core.models import AdminEvent

pytestmark = pytest.mark.django_db
SECURITY = "/api/auth/security/"
EMAIL = SECURITY + "email/"
RECOVER = SECURITY + "recover/"
REVOKE = SECURITY + "logout/"
ME, LOGIN, VERIFY = "/api/auth/me/", "/api/auth/login/", "/api/auth/login/verify/"
OLD, NEW = "legacy@example.edu", "new@example.edu"


def code(message):
    return re.search(r"\n(\d{6})\n", message.body).group(1)


def post(client, url, **body):
    return client.post(url, body, format="json")


def begin(client, password=PASSWORD, **extra):
    return post(client, LOGIN, username="s_a", password=password, **extra)


def start(client, address, password=PASSWORD):
    return post(client, EMAIL, step="start", email=address, password=password)


def confirm(client, address, pin, step="new"):
    return post(client, EMAIL, step=step, email=address, code=pin)


@pytest.fixture
def legacy(student_a):
    student_a.email = OLD
    student_a.save()
    return student_a


@pytest.fixture
def verified(legacy, settings):
    enable_mail()
    settings.LOGIN_DEVICE_VERIFICATION = True
    legacy.email_verified_at = timezone.now()
    legacy.save()
    return legacy


def test_upgrade_keeps_old_email_but_closes_all_editors(api, legacy, manager, ops, settings):
    settings.LOGIN_DEVICE_VERIFICATION = True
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


def test_verify_legacy_or_bind_first_address(api, student_a, mailoutbox, settings):
    enable_mail()
    client = api(student_a)
    assert start(client, NEW, "bad").status_code == 400 and not mailoutbox
    assert start(client, NEW).data == {"step": "new"}
    assert start(client, OLD).status_code == 429
    assert client.get(SECURITY).data["email"] == ""
    assert confirm(client, NEW, code(mailoutbox[0])).status_code == 204
    assert client.get(SECURITY).data["verified"]
    assert client.get(ME).data["email"] == NEW
    assert start(client, NEW).status_code == 400
    assert begin(api()).status_code == 200  # device checks are independently opt-in


def test_change_checks_both_in_order_and_signs_out_other_sessions(api, legacy, student_b, mailoutbox,
                                                                 django_capture_on_commit_callbacks):
    enable_mail()
    mine, elsewhere = api(legacy), api(legacy)
    assert start(mine, NEW).data == {"step": "old"}
    old = code(mailoutbox[0])
    assert mailoutbox[0].to == [OLD]
    assert confirm(mine, NEW, old).status_code == 400
    assert confirm(elsewhere, NEW, old, "old").status_code == 400
    assert confirm(mine, "third@example.edu", old, "old").status_code == 400
    assert confirm(mine, NEW, old, "old").data == {"step": "new"}
    assert confirm(mine, NEW, old, "old").status_code == 400
    new = code(mailoutbox[1])
    assert mailoutbox[1].to == [NEW]
    assert confirm(api(student_b), NEW, new).status_code == 400
    assert mine.get(ME).data["email"] == OLD
    assert elsewhere.get(ME).status_code == 200
    with django_capture_on_commit_callbacks(execute=True):
        assert confirm(mine, NEW, new).status_code == 204
    assert mailoutbox[-1].to == [OLD] and "已更换" in mailoutbox[-1].subject
    assert mine.get(ME).data["email"] == NEW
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


def test_ops_grants_recovery_but_only_member_completes(api, legacy, manager, ops, mailoutbox):
    enable_mail()
    url = f"/api/system/accounts/{legacy.pk}/recover-email/"
    entry = {"email": NEW, "verified": True, "password": PASSWORD}
    member, admin_client = api(legacy), api(ops)
    assert post(api(manager), url, **entry).status_code == 403
    assert post(admin_client, url, **{**entry, "verified": False}).status_code == 400
    assert post(admin_client, url, **{**entry, "password": "bad"}).status_code == 400
    assert post(admin_client, url, **entry).status_code == 204
    assert [m.to[0] for m in mailoutbox] == [NEW, OLD]
    assert "「无法使用原邮箱？」" in mailoutbox[0].body
    assert "当前邮箱尚未更改" in mailoutbox[1].body
    assert member.get(ME).data["email"] == OLD
    form = {"username": "s_a", "email": NEW, "code": code(mailoutbox[0]), "password": PASSWORD}
    assert post(api(), RECOVER, **{**form, "email": OLD}).status_code == 400
    guest = api()
    assert post(guest, RECOVER, **form).status_code == 204
    assert post(guest, RECOVER, **form).status_code == 400
    assert member.get(ME).status_code == guest.get(ME).status_code == 403
    legacy.refresh_from_db()
    assert legacy.email == NEW and legacy.email_verified_at
    log = list(AdminEvent.objects.filter(action="email_recovery").values("changes"))
    assert len(log) == 2 and not any(secret in str(log) for secret in (OLD, NEW, PASSWORD, form["code"]))


def test_server_recovery_requires_human_confirmation(ops, mailoutbox, monkeypatch):
    ops.email = OLD
    ops.save()
    enable_mail()
    monkeypatch.setattr("builtins.input", lambda _: NEW)
    with pytest.raises(CommandError):
        call_command("authorize_email_recovery", "ops", operator="ops")
    call_command("authorize_email_recovery", "ops", operator="ops", identity_checked=True)
    assert mailoutbox[0].to == [NEW]
    ops.refresh_from_db()
    assert ops.email == OLD  # only the owner can actually confirm with the mailed code


def test_unverified_login_challenge_and_revoking_trust(api, verified, mailoutbox, settings):
    settings.LOGIN_ALERTS_ENABLED = settings.LOGIN_AUDIT_ENABLED = True
    other = api(verified)
    client = APIClient(HTTP_USER_AGENT="Mozilla/5.0 (Windows NT 10.0) Chrome/122.0")
    assert begin(client).data["code"] == "verify_browser"
    assert client.get(ME).status_code == 403
    assert not LoginEvent.objects.exists()  # no success until the second step
    pin = code(mailoutbox[0])
    assert post(api(), VERIFY, code=pin).status_code == 400
    assert post(client, VERIFY, code=pin, remember=True).data["id"] == verified.pk
    assert post(client, VERIFY, code=pin).status_code == 400
    assert len(mailoutbox) == 2 and "登录提醒" in mailoutbox[-1].subject
    assert client.cookies[devices.COOKIE]["httponly"]
    dashboard = client.get(SECURITY)
    assert len(dashboard.data["history"]) == 1
    assert client.session.session_key not in str(dashboard.content)
    here = next(row for row in dashboard.data["devices"] if row["current"])
    assert here["active"] and here["trusted_until"] and here["name"] == "Chrome · Windows"
    assert post(client, REVOKE, device=str(here["id"])).status_code == 404
    client.post("/api/auth/logout/")
    assert begin(client).status_code == 200  # still this trusted browser
    again = next(r for r in client.get(SECURITY).data["devices"] if r["current"])
    assert again["trusted_until"] == here["trusted_until"] and len(mailoutbox) == 2
    assert post(other, REVOKE, device=str(again["id"])).status_code == 204
    assert client.get(ME).status_code == 403
    cache.clear()
    assert begin(client).data["code"] == "verify_browser"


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


def test_untrusted_by_default_and_expired_login_code(api, verified, mailoutbox, monkeypatch):
    client = api()
    with monkeypatch.context() as patch:
        patch.setattr(email_codes, "TTL", -1)
        assert begin(client).data["code"] == "verify_browser"
    assert post(client, VERIFY, code=code(mailoutbox[0])).status_code == 400
    assert begin(client).status_code == 429
    cache.clear()
    assert begin(client).data["code"] == "verify_browser"
    form = {"code": code(mailoutbox[-1])}
    assert post(client, VERIFY, **form).status_code == 200
    assert devices.COOKIE not in client.cookies
    assert not WebDevice.objects.get(user=verified).trusted_until
    client.post("/api/auth/logout/")
    cache.clear()
    assert begin(client).data["code"] == "verify_browser"
    verified.set_password("changed")
    verified.save()
    assert post(client, VERIFY, code=code(mailoutbox[-1])).status_code == 400
    assert client.get(ME).status_code == 403


def test_logout_and_suspension_do_not_leave_reusable_devices(api, verified, manager, mailoutbox):
    normal = api(verified)
    normal.post("/api/auth/logout/")
    assert not verified.web_devices.exists()
    client = api()
    assert begin(client).data["code"] == "verify_browser"
    assert post(client, VERIFY, code=code(mailoutbox[0]), remember=True).status_code == 200
    operator = api(manager)
    url = f"/api/members/{verified.pk}/"
    assert operator.patch(url, {"is_active": False}, format="json").status_code == 200
    assert operator.patch(url, {"is_active": True}, format="json").status_code == 200
    assert client.get(ME).status_code == 403
    assert not verified.web_devices.exists()
    cache.clear()
    assert begin(client).data["code"] == "verify_browser"


def test_cancel_current_trust_without_signing_out(api, verified, mailoutbox):
    client = api()
    assert begin(client).data["code"] == "verify_browser"
    assert post(client, VERIFY, code=code(mailoutbox[0]), remember=True).status_code == 200
    cookie = client.cookies[devices.COOKIE].value
    assert post(client, REVOKE, forget_current=True, all_others=True).status_code == 400
    assert post(client, REVOKE, forget_current=True).status_code == 204
    assert not client.get(SECURITY).data["devices"][0]["trusted_until"]
    assert client.cookies[devices.COOKIE]["max-age"] == 0
    client.post("/api/auth/logout/")
    cache.clear()
    client.cookies[devices.COOKIE] = cookie
    assert begin(client).data["code"] == "verify_browser"


def test_browser_check_is_per_account_and_trust_expires(api, verified, student_b, mailoutbox):
    student_b.email = NEW
    student_b.email_verified_at = timezone.now()
    student_b.save()
    a, b = api(), api()
    assert begin(a).data["code"] == "verify_browser"
    assert post(b, LOGIN, username="s_b", password=PASSWORD).data["code"] == "verify_browser"
    for _ in range(12):
        assert post(a, VERIFY, code="bad").status_code == 400
    assert post(a, VERIFY, code="bad").status_code == 429
    assert post(b, VERIFY, code=code(mailoutbox[1]), remember=True).status_code == 200
    b.post("/api/auth/logout/")
    student_b.web_devices.update(trusted_until=timezone.now() - timedelta(seconds=1))
    cache.clear()
    assert post(b, LOGIN, username="s_b", password=PASSWORD).data["code"] == "verify_browser"


def test_csrf_protects_verification_and_recovery(verified, mailoutbox):
    client = APIClient(enforce_csrf_checks=True)
    client.get("/api/auth/csrf/")
    login = client.post(LOGIN, {"username": "s_a", "password": PASSWORD}, format="json",
                        HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)
    assert login.data["code"] == "verify_browser"
    pin = code(mailoutbox[0])
    assert post(client, VERIFY, code=pin).status_code == 403
    assert post(client, RECOVER, username="s_a", password=PASSWORD, code=pin, email=NEW).status_code == 403
    assert client.get(ME).status_code == 403


@pytest.mark.django_db(transaction=True)
def test_concurrent_confirmations_change_the_mailbox_once(api, legacy, mailoutbox):
    enable_mail()
    first = api(legacy)
    assert start(first, NEW).data["step"] == "old"
    assert confirm(first, NEW, code(mailoutbox[0]), "old").data["step"] == "new"
    pin = code(mailoutbox[1])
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
    assert legacy.email == NEW and len(mailoutbox) == 3


def test_mail_downtime_does_not_bypass_an_enforced_check(api, verified, monkeypatch, settings):
    monkeypatch.setattr(security_email.mail, "enabled", lambda: False)
    client = api()
    assert begin(client).data["code"] == "mail_off"
    assert client.get(ME).status_code == 403
    settings.LOGIN_DEVICE_VERIFICATION = False
    assert begin(client).status_code == 200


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
