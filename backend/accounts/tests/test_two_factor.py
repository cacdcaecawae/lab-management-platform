import base64
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import sign_in, two_factor
from conftest import PASSWORD, enable_mail, make_user
from core.models import AdminEvent

pytestmark = pytest.mark.django_db
SETTINGS = "/api/auth/security/two-factor/"
ME, SECURITY = "/api/auth/me/", "/api/auth/security/"
LOGIN, VERIFY = "/api/auth/login/", "/api/auth/login/verify/"
KEY = b"12345678901234567890"
STEP = 57000000


def post(client, url, **data):
    return client.post(url, data, format="json")


def prepare(user):
    user.totp_secret = two_factor.cipher().encrypt(KEY).decode()
    user.totp_enabled_at = timezone.now()
    user.save(update_fields=["totp_secret", "totp_enabled_at"])
    return two_factor.new_codes(user).data["recovery_codes"]


def challenge(client, user, password=PASSWORD):
    response = post(client, LOGIN, username=user.username, password=password)
    assert response.status_code == 403 and response.data["code"] == "two_factor_required"
    assert client.get(ME).status_code == 403


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(two_factor, "time", SimpleNamespace(time=lambda: STEP * 30))


def test_enable_requires_password_and_code_in_same_session(api, student_a):
    mine, other = api(student_a), api(student_a)
    assert post(mine, SETTINGS, action="setup", password="bad").status_code == 400
    first = post(mine, SETTINGS, action="setup", password=PASSWORD)
    assert first["Cache-Control"] == "no-store"
    key = first.data["secret"]
    assert first.data["uri"] == f"otpauth://totp/Phase:s_a?secret={key}&issuer=Phase"
    pin = two_factor.totp(base64.b32decode(key), STEP)
    assert key not in str(dict(mine.session))
    assert post(other, SETTINGS, action="enable", code=pin).status_code == 409
    assert post(mine, SETTINGS, action="enable", code="bad").status_code == 400
    assert not mine.get(SECURITY).data["two_factor_enabled"]
    enabled = post(mine, SETTINGS, action="enable", code=pin)
    assert enabled["Cache-Control"] == "no-store"
    codes = enabled.data["recovery_codes"]
    assert len(set(codes)) == 10
    student_a.refresh_from_db()
    assert two_factor.cipher().decrypt(student_a.totp_secret.encode()) == base64.b32decode(key)
    assert key not in student_a.totp_secret and student_a.totp_last_step == STEP
    assert len(student_a.recovery_hashes) == 10 and not set(codes).intersection(student_a.recovery_hashes)
    assert two_factor.SETUP not in mine.session
    assert other.get(ME).status_code == 403
    assert post(mine, SETTINGS, action="setup", password=PASSWORD).status_code == 409
    assert mine.get(ME).data["two_factor_enabled"]
    overview = mine.get(SECURITY).data
    assert overview["two_factor_enabled"] and overview["recovery_codes_remaining"] == 10
    assert key not in str(overview) and codes[0] not in str(overview)
    browser = api()
    challenge(browser, student_a)
    assert post(browser, VERIFY, code=pin).status_code == 400


def test_setup_expires_and_initial_password_cannot_enroll(api, student_a):
    browser = api(student_a)
    first = post(browser, SETTINGS, action="setup", password=PASSWORD)
    pin = two_factor.totp(base64.b32decode(first.data["secret"]), STEP)
    session = browser.session
    session[two_factor.SETUP][1] = two_factor.cipher().encrypt_at_time(
        base64.b32decode(first.data["secret"]), current_time=1).decode()
    session.save()
    assert post(browser, SETTINGS, action="enable", code=pin).status_code == 409
    student_a.must_change_password = True
    student_a.save(update_fields=["must_change_password"])
    assert post(browser, SETTINGS, action="setup", password=PASSWORD).status_code == 403


@pytest.mark.parametrize(("offset", "valid"), [(-2, False), (-1, True), (0, True), (1, True), (2, False)])
def test_rfc_6238_skew_and_replay(api, student_a, offset, valid):
    assert two_factor.totp(KEY, 59 // 30) == "287082"  # RFC 6238 Appendix B, last six digits
    prepare(student_a)
    browser = api()
    challenge(browser, student_a)
    pin = two_factor.totp(KEY, STEP + offset)
    response = post(browser, VERIFY, code=pin)
    if not valid:
        assert response.status_code == 400 and browser.get(ME).status_code == 403
        return
    assert response.status_code == 200 and browser.get(ME).data["id"] == student_a.pk
    browser.post("/api/auth/logout/")
    challenge(browser, student_a)
    assert post(browser, VERIFY, code=pin).status_code == 400


def test_pending_login_requires_csrf_even_with_a_valid_code(student_a):
    recovery = prepare(student_a)[0]
    browser = APIClient(enforce_csrf_checks=True)
    assert browser.get("/api/auth/csrf/").status_code == 204
    csrf = {"HTTP_X_CSRFTOKEN": browser.cookies["csrftoken"].value}
    login = browser.post(LOGIN, {"username": student_a.username, "password": PASSWORD}, format="json", **csrf)
    assert login.data["code"] == "two_factor_required"
    assert post(browser, VERIFY, code=recovery).status_code == 403
    assert browser.get(ME).status_code == 403
    assert browser.post(VERIFY, {"code": recovery}, format="json", **csrf).status_code == 200
    assert browser.get(ME).data["id"] == student_a.pk


def test_attempt_limit_and_expiry(api, student_a, monkeypatch):
    prepare(student_a)
    browser = api()
    challenge(browser, student_a)
    for _ in range(4):
        assert post(browser, VERIFY, code="bad").data["code"] == "invalid_two_factor"
    assert post(browser, VERIFY, code="bad").data["code"] == "two_factor_expired"
    assert sign_in.PENDING not in browser.session
    assert post(browser, VERIFY, code=two_factor.totp(KEY, STEP)).status_code == 403
    challenge(browser, student_a)
    expires = browser.session[sign_in.PENDING][-1]
    monkeypatch.setattr(sign_in, "time", SimpleNamespace(time=lambda: expires))
    assert post(browser, VERIFY, code=two_factor.totp(KEY, STEP)).data["code"] == "two_factor_expired"
    assert browser.get(ME).status_code == 403


def test_wrong_codes_in_a_row_pause_sign_in(api, student_a, mailoutbox, monkeypatch,
                                            django_capture_on_commit_callbacks):
    monkeypatch.setattr(sign_in.VerificationRate, "rate", "60/min")
    enable_mail()
    student_a.email, student_a.email_verified_at = "owner@example.edu", timezone.now()
    student_a.save()
    recovery = prepare(student_a)[0]
    browser = api()

    def guess(times):
        challenge(browser, student_a)
        return [post(browser, VERIFY, code="bad").status_code for _ in range(times)]

    assert guess(4) == [400] * 4
    assert post(browser, VERIFY, code=two_factor.totp(KEY, STEP)).status_code == 200  # a success starts over
    browser.post("/api/auth/logout/")
    assert guess(5) == [400] * 4 + [403]
    with django_capture_on_commit_callbacks(execute=True):
        assert guess(5) == [400] * 4 + [429]
    assert len(mailoutbox) == 1 and "动态码连续输错" in mailoutbox[0].subject
    response = post(browser, VERIFY, code=recovery)
    assert response.status_code == 429 and response.data["code"] == "two_factor_locked"
    cache.clear()  # the pause has passed
    assert guess(0) == [] and post(browser, VERIFY, code=two_factor.totp(KEY, STEP + 1)).status_code == 200


def test_recovery_used_once_and_regeneration_requires_proof(api, student_a, mailoutbox, settings,
                                                            django_capture_on_commit_callbacks):
    enable_mail()
    settings.LOGIN_ALERTS_ENABLED = True
    student_a.email, student_a.email_verified_at = "owner@example.edu", timezone.now()
    student_a.save()
    codes = prepare(student_a)
    browser = api()
    with django_capture_on_commit_callbacks(execute=True):
        challenge(browser, student_a)
    assert not mailoutbox
    with django_capture_on_commit_callbacks(execute=True):
        response = post(browser, VERIFY, code=codes[0].lower())
    assert response.data["recovery_codes_remaining"] == 9
    assert any("已使用恢复码" in m.subject and "9" in m.body for m in mailoutbox)
    assert any("新设备登录" in m.subject for m in mailoutbox)
    assert all(codes[0] not in m.body for m in mailoutbox)
    assert post(browser, SETTINGS, action="regenerate", password="bad", code=codes[1]).status_code == 400
    assert post(browser, SETTINGS, action="regenerate", password=PASSWORD, code=codes[0]).status_code == 400
    new = post(browser, SETTINGS, action="regenerate", password=PASSWORD, code=codes[1]).data["recovery_codes"]
    assert len(new) == 10 and set(new).isdisjoint(codes)
    assert post(browser, SETTINGS, action="disable", password=PASSWORD, code=codes[2]).status_code == 400
    assert post(browser, SETTINGS, action="disable", password=PASSWORD, code=new[0]).status_code == 204
    student_a.refresh_from_db()
    assert not student_a.two_factor_enabled and not student_a.totp_secret and not student_a.recovery_hashes
    assert browser.get(SECURITY).data["recovery_codes_remaining"] == 0
    assert post(api(), LOGIN, username=student_a.username, password=PASSWORD).status_code == 200


def test_email_cooldown_does_not_consume_the_next_app_code(api, student_a):
    enable_mail()
    prepare(student_a)
    browser = api(student_a)
    body = {"step": "start", "password": PASSWORD, "email": "member@example.edu"}
    assert post(browser, SECURITY + "email/", code=two_factor.totp(KEY, STEP), **body).status_code == 200
    result = post(browser, SECURITY + "email/", code=two_factor.totp(KEY, STEP + 1), **body)
    assert result.status_code == 429 and "一分钟" in result.data["message"]
    student_a.refresh_from_db()
    assert student_a.totp_last_step == STEP


def test_email_requires_app_and_password_reset_does_not_clear_mfa(api, student_a, mailoutbox):
    enable_mail()
    codes = prepare(student_a)
    browser = api(student_a)
    email = "owner@example.edu"
    url = SECURITY + "email/"
    start = {"email": email, "step": "start", "password": PASSWORD}
    assert post(browser, url, **start).status_code == 400
    assert post(browser, url, code=codes[0], **start).status_code == 400
    assert not mailoutbox
    assert post(browser, url, code=two_factor.totp(KEY, STEP), **start).data["step"] == "new"
    pin = re.search(r"\n(\d{6})\n", mailoutbox[-1].body).group(1)
    assert post(browser, url, step="new", email=email, code=pin).status_code == 204
    pending = api()
    challenge(pending, student_a)
    owner = {"username": student_a.username, "email": email}
    assert post(api(), "/api/auth/password/forgot/", **owner).status_code == 204
    pin = re.search(r"\n(\d{6})\n", mailoutbox[-1].body).group(1)
    password = "Reset-2026-pass!"
    assert post(api(), "/api/auth/password/reset/", email_code=pin, password=password, **owner).status_code == 204
    assert post(pending, VERIFY, code=codes[0]).data["code"] == "two_factor_expired"
    assert browser.get(ME).status_code == 403
    challenge(browser, student_a, password)
    assert post(browser, VERIFY, code=codes[0]).status_code == 200


def test_member_permissions_and_admin_recovery(api, manager, student_a, student_b, advisor, other_manager,
                                               ops, mailoutbox, django_capture_on_commit_callbacks):
    enable_mail()
    student_a.email, student_a.email_verified_at = "member@example.edu", timezone.now()
    student_a.save()
    prepare(student_a)
    elsewhere = api(student_a)
    approver = make_user("approver", student_a.group, is_approver=True)
    another = make_user("mgr2", student_a.group, is_manager=True)
    mgr, system = api(manager), api(ops)
    path = f"/api/members/{student_a.pk}/"
    body = {"identity_checked": True, "password": PASSWORD}
    assert "two_factor_enabled" not in api(student_b).get(path).data
    assert "two_factor_enabled" not in api(advisor).get(path).data
    assert mgr.get(path).data["two_factor_enabled"]
    accounts = system.get("/api/system/accounts/").data["results"]
    assert next(row for row in accounts if row["id"] == student_a.pk)["two_factor_enabled"]
    assert "totp_secret" not in mgr.get(path).data and "recovery_hashes" not in mgr.get(path).data
    url = path + "disable-two-factor/"
    assert post(api(student_b), url, **body).status_code == 403
    assert post(api(other_manager), url, **body).status_code == 404
    for user in (advisor, approver, another):
        assert post(mgr, f"/api/members/{user.pk}/disable-two-factor/", **body).status_code == 404
    assert post(mgr, f"/api/members/{manager.pk}/disable-two-factor/", **body).status_code == 403
    assert post(mgr, url, password=PASSWORD).status_code == 400
    assert post(mgr, url, identity_checked=True, password="bad").status_code == 400
    prepare(manager)
    assert post(mgr, url, **body).status_code == 400
    assert not AdminEvent.objects.exists()
    with django_capture_on_commit_callbacks(execute=True):
        assert post(mgr, url, code=two_factor.totp(KEY, STEP), **body).status_code == 204
    assert elsewhere.get(ME).status_code == 403
    event = AdminEvent.objects.get(action="disable_two_factor")
    assert (event.actor_id, event.target_id) == (manager.pk, student_a.pk)
    assert event.changes == [{"field": "二次验证", "old": "开启", "new": "关闭"}]
    assert mailoutbox[-1].to == [student_a.email] and "关闭" in mailoutbox[-1].subject
    assert not mgr.get(path).data["two_factor_enabled"]
    prepare(advisor)
    assert post(system, f"/api/system/accounts/{advisor.pk}/disable-two-factor/", **body).status_code == 204
    assert post(system, f"/api/system/accounts/{ops.pk}/disable-two-factor/", **body).status_code == 404


def test_ops_server_command_requires_identity_check(api, student_a, ops):
    prepare(ops)
    browser = api(ops)
    with pytest.raises(CommandError):
        call_command("disable_two_factor", ops.username, operator=ops.username)
    with pytest.raises(CommandError):
        call_command("disable_two_factor", student_a.username, operator=ops.username, identity_checked=True)
    with pytest.raises(CommandError):
        call_command("disable_two_factor", ops.username, operator=student_a.username, identity_checked=True)
    call_command("disable_two_factor", ops.username, operator=ops.username, identity_checked=True)
    ops.refresh_from_db()
    assert not ops.two_factor_enabled and browser.get(ME).status_code == 403
    assert AdminEvent.objects.filter(action="disable_two_factor", actor_id=ops.pk, target_id=ops.pk).exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("method", ["totp", "recovery"])
def test_two_browser_sessions_cannot_reuse_a_code(api, student_a, method):
    codes = prepare(student_a)
    code = codes[0] if method == "recovery" else two_factor.totp(KEY, STEP)
    browsers = [api(), api()]
    for client in browsers:
        challenge(client, student_a)
    barrier = Barrier(2, timeout=10)

    def complete(client):
        try:
            barrier.wait()
            return post(client, VERIFY, code=code).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(complete, browsers)) == [200, 400]
    assert sorted(c.get(ME).status_code for c in browsers) == [200, 403]
