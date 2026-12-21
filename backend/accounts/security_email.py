"""A mail code binds the new address, the current account state and one password-checked session."""
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework import serializers
from rest_framework.exceptions import Throttled, ValidationError
from rest_framework.response import Response

from core import mail
from core.exceptions import Conflict, MailFailed

from . import email_codes, two_factor
from .devices import SecurityRate, SecurityView, clear_others, locked_account


def subject(user, address, session):
    return salted_hmac("phase.email", f"{two_factor.stamp(user)}\n{address}\n{session}").hexdigest()


def send_code(user, key, address, cooldown):
    code = email_codes.fresh()
    body = (f"您正在为 Phase 账号【{user.username}】验证安全邮箱。\n\n{code}\n\n"
            f"验证码 {email_codes.TTL // 60} 分钟内有效。请勿转发或告诉他人，包括管理员。"
            "如果不是您本人操作，请忽略这封邮件。")
    if not mail.send_quietly("[Phase] 验证安全邮箱", body, [address], "安全邮箱验证码", highlight=code, heading="验证安全邮箱"):
        cache.delete(cooldown)
        raise MailFailed("验证码没有发出去，请稍后重试或联系运维")
    email_codes.keep(key, code, "email_new")


def set_address(user, address, current):
    old = user.email
    user.email = address
    user.email_verified_at = timezone.now()
    user.save(update_fields=["email", "email_verified_at"])
    if old.lower() != address.lower():
        clear_others(user, current)
        email_codes.forget(f"{user.username}\n{old}", "reset")
        if old:
            transaction.on_commit(lambda: mail.send_quietly(
                "[Phase] 安全邮箱已更换", "您的 Phase 安全邮箱已更换。如果不是您本人操作，请立即联系管理员。",
                [old], "邮箱变更通知", heading="安全邮箱已更换"))


class AddressStep(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    step = serializers.ChoiceField(choices=("start", "new"))
    password = serializers.CharField(trim_whitespace=False, required=False)
    code = serializers.RegexField(r"\A[0-9]{6}\Z", required=False)

    def validate(self, attrs):
        field = "password" if attrs["step"] == "start" else "code"
        if not attrs.get(field):
            raise serializers.ValidationError({field: ["请填写当前密码" if field == "password" else "请输入验证码"]})
        return attrs


class ChangeEmail(SecurityView):
    throttle_classes = [SecurityRate]

    def post(self, request):
        data = AddressStep(data=request.data)
        data.is_valid(raise_exception=True)
        args = data.validated_data
        address, step = args["email"], args["step"]
        with transaction.atomic():
            user = locked_account(request)
            if address.lower() == user.email.lower():
                if user.email_verified_at:
                    raise ValidationError({"email": ["当前邮箱已验证"]})
                address = user.email
            key = subject(user, address, request.session.session_key)
            if step == "start":
                if not mail.enabled():
                    raise Conflict("邮件服务未开启，请联系运维", code="mail_off")
                # The database cache rolls back with bad credentials. A cooldown must not consume the app code.
                cooldown = f"security_mail_{user.pk}"
                if not cache.add(cooldown, True, email_codes.COOLDOWN):
                    raise Throttled(detail="刚发过验证码，请一分钟后再试")
                two_factor.check_owner(user, args["password"], args.get("code"), allow_recovery=False)
            elif email_codes.matches(key, args["code"], "email_new"):
                email_codes.forget(key, "email_new")
                set_address(user, address, request.session.session_key)
                return Response(status=204)
        # Leave the transaction before reporting a wrong guess so its counter is committed.
        if step != "start":
            raise ValidationError({"code": ["验证码不对或已过期，请重新获取"]})
        send_code(user, key, address, cooldown)
        return Response({"step": "new"})
