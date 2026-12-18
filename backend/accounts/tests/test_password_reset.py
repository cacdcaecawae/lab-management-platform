"""A forgotten password, reset with a code mailed to the account's own address (accounts.password_reset)."""

import re

import pytest
from rest_framework.test import APIClient

from accounts import email_codes
from accounts.models import User
from conftest import PASSWORD, enable_mail, make_user

pytestmark = pytest.mark.django_db

FORGOT, RESET = "/api/auth/password/forgot/", "/api/auth/password/reset/"
ADDRESS = {"HTTP_X_FORWARDED_FOR": "10.0.0.7"}
NEW = "Reset-2026-pass!"


def ask(username, email):
    return APIClient().post(FORGOT, {"username": username, "email": email}, format="json", **ADDRESS)


def reset(username, email, code, password=NEW):
    body = {"username": username, "email": email, "email_code": code, "password": password}
    return APIClient().post(RESET, body, format="json", **ADDRESS)


def signs_in(username, password):
    return APIClient().post("/api/auth/login/", {"username": username, "password": password}, format="json").status_code == 200


def test_offered_only_while_mail_is_on(student_a, mailoutbox):
    assert APIClient().get(FORGOT).data == {"available": False}
    student_a.email = "a@example.edu"
    student_a.save()
    assert ask("s_a", "a@example.edu").status_code == 409 and not mailoutbox
    enable_mail()
    assert APIClient().get(FORGOT).data == {"available": True}


def test_a_member_resets_with_the_code_mailed_to_their_own_address(api, group, mailoutbox):
    enable_mail()
    member = make_user("s_r", group, email="Reader@Example.edu", must_change_password=True)
    elsewhere = api(member)  # signed in on another device
    assert ask("s_r", "reader@example.edu ").status_code == 204  # the address in any case
    [message] = mailoutbox
    assert message.to == ["Reader@example.edu"] and message.subject == "[Phase] 重置密码验证码"
    assert "【s_r】" in message.body and message.body.startswith("重置密码\n\n你好，s_r：")
    code = re.search(r"\n(\d{6})\n", message.body).group(1)
    assert ask("s_r", "reader@example.edu").status_code == 429 and len(mailoutbox) == 1  # one a minute

    assert reset("s_r", "reader@example.edu", "000000" if code != "000000" else "111111").status_code == 400
    weak = reset("s_r", "reader@example.edu", code, "123")
    assert weak.status_code == 400 and "password" in weak.data["errors"]  # the code stays good for another try
    assert reset("s_r", "reader@example.edu", code).status_code == 204
    member.refresh_from_db()
    assert not member.must_change_password and signs_in("s_r", NEW) and not signs_in("s_r", PASSWORD)
    assert elsewhere.get("/api/auth/me/").status_code == 403  # the other session is signed out
    assert mailoutbox[-1].subject == "[Phase] 密码已修改" and mailoutbox[-1].to == ["Reader@example.edu"]
    assert reset("s_r", "reader@example.edu", code, "Another-2026-pass!").status_code == 400  # used up


def test_the_answer_does_not_tell_whether_the_number_and_address_belong_together(group, ops, mailoutbox):
    enable_mail()
    make_user("s_r", group, email="reader@example.edu")
    make_user("s_left", group, email="left@example.edu", is_active=False)
    make_user("s_wait", group, email="wait@example.edu", is_active=False, pending=True)
    ops.email = "ops@example.edu"
    ops.save()
    advisor = make_user("adv_r", group, User.Role.ADVISOR, email="adv@example.edu")
    for username, email in [("s_r", "other@example.edu"), ("nobody", "reader@example.edu"), ("s_left", "left@example.edu"),
                            ("s_wait", "wait@example.edu"), ("ops", "ops@example.edu")]:
        assert ask(username, email).status_code == 204 and ask(username, email).status_code == 429
        assert reset(username, email, "123456").status_code == 400
    assert not mailoutbox  # ops sets its password on the server
    assert ask(advisor.username, "adv@example.edu").status_code == 204 and len(mailoutbox) == 1  # advisors may


def test_wrong_guesses_void_the_code(group, mailoutbox):
    enable_mail()
    make_user("s_r", group, email="reader@example.edu")
    ask("s_r", "reader@example.edu")
    code = re.search(r"\n(\d{6})\n", mailoutbox[0].body).group(1)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(email_codes.TRIES):
        assert reset("s_r", "reader@example.edu", wrong).status_code == 400
    assert reset("s_r", "reader@example.edu", code).status_code == 400 and signs_in("s_r", PASSWORD)


def test_reset_codes_and_registration_codes_are_apart(group, mailoutbox):
    enable_mail()
    make_user("s_r", group, email="reader@example.edu")
    ask("s_r", "reader@example.edu")
    code = re.search(r"\n(\d{6})\n", mailoutbox[0].body).group(1)
    assert not email_codes.matches("reader@example.edu", code) and email_codes.wait("reader@example.edu") == 0
