"""Authenticator codes for website sessions. Callers hold the account row lock when consuming a code."""
import base64
import hashlib
import hmac
import re
import secrets
import time
from urllib.parse import quote

from cryptography.fernet import InvalidToken
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from core import audit, mail
from core.credentials import site_cipher
from core.exceptions import Conflict

from .devices import SecurityRate, SecurityView, clear_others, locked_account

SETUP = "phase_authenticator_setup"


def cipher():
    return site_cipher("phase.totp.v1", "authenticator-secret")


def stamp(user):
    return salted_hmac("phase.account", f"{user.pk}\n{user.username}\n{user.password}\n{user.email}\n"
                       f"{user.email_verified_at}\n{user.totp_enabled_at}").hexdigest()


def totp(secret, step):
    # RFC 6238 with the default authenticator app profile (SHA-1, 6 digits, 30 seconds).
    digest = hmac.digest(secret, step.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 15
    value = int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff
    return f"{value % 1_000_000:06d}"


def recovery_hash(user, code):
    return hashlib.sha256(f"{user.pk}:{code}".encode()).hexdigest()


def new_codes(user):
    # 120 random bits per code. Only the response contains the printable version.
    codes = [base64.b32encode(secrets.token_bytes(15)).decode() for _ in range(10)]
    user.recovery_hashes = [recovery_hash(user, code) for code in codes]
    user.save(update_fields=["recovery_hashes"])
    readable = ["-".join(code[i:i + 6] for i in range(0, len(code), 6)) for code in codes]
    return Response({"recovery_codes": readable}, headers={"Cache-Control": "no-store"})


def notify(user, title, message):
    if user.email and user.email_verified_at:
        address = user.email
        transaction.on_commit(lambda: mail.send_quietly(
            f"[Phase] {title}", message + "\n如果不是您本人操作，请尽快联系管理员。",
            [address], title, heading=title, link="/security"))


def consume(user, code, *, allow_recovery=True):
    if not user.two_factor_enabled or not isinstance(code, str) or len(code) > 48:
        return None
    code = code.strip()
    if re.fullmatch(r"[0-9]{6}", code):
        try:
            secret = cipher().decrypt(user.totp_secret.encode())
        except InvalidToken:
            return None
        now = int(time.time()) // 30
        for step in (now, now - 1, now + 1):
            if user.totp_last_step is not None and step <= user.totp_last_step:
                continue
            if secrets.compare_digest(totp(secret, step), code):
                user.totp_last_step = step
                user.save(update_fields=["totp_last_step"])
                return "totp"
    elif allow_recovery:
        digest = recovery_hash(user, code.replace("-", "").upper())
        if digest in user.recovery_hashes:
            user.recovery_hashes.remove(digest)
            user.save(update_fields=["recovery_hashes"])
            return "recovery"
    return None


def check_owner(user, password, code, *, allow_recovery=True):
    if not isinstance(password, str) or not password or not user.check_password(password):
        raise ValidationError({"password": ["当前密码不正确"]})
    if user.two_factor_enabled and not consume(user, code, allow_recovery=allow_recovery):
        message = "请输入有效的动态码或恢复码" if allow_recovery else "请输入有效的动态码"
        raise ValidationError({"code": [message]})


def disable(user, *, actor=None, current=None):
    if not user.two_factor_enabled:
        raise Conflict("此账号未开启二次验证")
    user.totp_secret = ""
    user.totp_enabled_at = user.totp_last_step = None
    user.recovery_hashes = []
    user.save(update_fields=["totp_secret", "totp_enabled_at", "totp_last_step", "recovery_hashes"])
    clear_others(user, current)
    if actor:
        audit.record(actor, "disable_two_factor", target=user, before={"二次验证": "开启"}, after={"二次验证": "关闭"})
    notify(user, "二次验证已关闭", "管理员已核实身份并关闭了您账号的二次验证。" if actor else "您已关闭二次验证。")


class SettingsForm(serializers.Serializer):
    action = serializers.ChoiceField(choices=("setup", "enable", "regenerate", "disable"))
    password = serializers.CharField(trim_whitespace=False, required=False)
    code = serializers.CharField(max_length=48, required=False)


class TwoFactor(SecurityView):
    throttle_classes = [SecurityRate]

    @transaction.atomic
    def post(self, request):
        form = SettingsForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        action = data["action"]
        user = locked_account(request)
        if action in ("setup", "enable"):
            if user.two_factor_enabled:
                raise Conflict("已开启二次验证")
            if action == "setup":
                check_owner(user, data.get("password", ""), "")
                secret = secrets.token_bytes(20)
                request.session[SETUP] = [stamp(user), cipher().encrypt(secret).decode()]
                key = base64.b32encode(secret).decode()
                uri = f"otpauth://totp/Phase:{quote(user.username, safe='')}?secret={key}&issuer=Phase"
                return Response({"secret": key, "uri": uri}, headers={"Cache-Control": "no-store"})

            owner, token = request.session.get(SETUP, ("", ""))
            try:
                if owner != stamp(user):
                    raise InvalidToken
                cipher().decrypt(token.encode(), ttl=600)
            except InvalidToken:
                raise Conflict("绑定已过期，请重新开始") from None
            user.totp_secret = token
            user.totp_enabled_at = timezone.now()
            if not consume(user, data.get("code"), allow_recovery=False):
                raise ValidationError({"code": ["动态码不正确，请重试"]})
            request.session.pop(SETUP)
            user.save(update_fields=["totp_secret", "totp_enabled_at"])
            clear_others(user, request.session.session_key)
            notify(user, "二次验证已开启", "您的账号已启用身份验证器。")
            return new_codes(user)

        if not user.two_factor_enabled:
            raise Conflict("此账号未开启二次验证")
        check_owner(user, data.get("password", ""), data.get("code"))
        if action == "regenerate":
            notify(user, "恢复码已更新", "旧恢复码已失效。")
            return new_codes(user)
        disable(user, current=request.session.session_key)
        return Response(status=204)
