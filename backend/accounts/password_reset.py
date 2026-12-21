"""A forgotten password: a code mailed to the account's own address, then a new password. Asked for with the student
number and the address together, and answered the same way whether or not they belong to one account, so the page
tells nobody who has an account here or which address it uses. The ops account is left out: whoever reads its mailbox
would hold the whole site; ops sets its password on the server (manage.py changepassword)."""

import hashlib

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers, status
from rest_framework.exceptions import Throttled, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from core import mail
from core.exceptions import Conflict

from . import email_codes
from .devices import clear_others
from .login_audit import source_address
from .models import User

KIND = "reset"  # email_codes keeps these apart from registration codes


class Ask(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField(max_length=254)


class Reset(Ask):
    email_code = serializers.CharField(max_length=12, allow_blank=True)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


def asked(data):
    return f"{data['username']}\n{data['email']}"


def account(data, *, lock=False):
    """The member the student number and address both belong to, or None. Not ops, not one waiting for approval or
    stopped."""
    users = User.objects.select_for_update() if lock else User.objects
    user = users.filter(
        username=data["username"], is_active=True, pending=False, is_superuser=False, is_staff=False,
    ).first()
    return user if user and user.email.strip().lower() == data["email"].lower() else None


class ResetRateThrottle(SimpleRateThrottle):
    """Per source address, counted apart for asking for a code and for using one. One address may be a whole campus,
    but forgetting a password is rarer than registering."""

    rate = "30/hour"

    def get_cache_key(self, request, view):
        key = f"{type(view).__name__}|{source_address(request) or ''}"
        return "throttle_password_reset_" + hashlib.sha256(key.encode()).hexdigest()


@method_decorator(csrf_protect, name="dispatch")
class ForgotPasswordView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ResetRateThrottle]

    def get_throttles(self):
        return super().get_throttles() if self.request.method == "POST" else []  # the sheet asking is no request

    def get(self, request):
        """Whether the sign-in sheet offers it: only while the site's mail is on."""
        return Response({"available": mail.enabled()})

    def post(self, request):
        if not mail.enabled():
            raise Conflict("本站没有开启邮件", code="mail_off")
        data = Ask(data=request.data)
        data.is_valid(raise_exception=True)
        key = asked(data.validated_data)
        left = email_codes.wait(key, KIND)
        if left:
            raise Throttled(detail=f"刚发过验证码，请 {left} 秒后再试")
        code = email_codes.fresh()
        user = account(data.validated_data)
        if user:
            body = (
                f"你好，{user.name}：\n\n你正在重置 Phase 账号【{user.username}】的密码，本次验证码：\n\n{code}\n\n"
                f"验证码 {email_codes.TTL // 60} 分钟内有效，请勿告诉他人。\n如果不是你本人操作，请忽略这封邮件，密码不会改变。"
            )
            mail.send_quietly("[Phase] 重置密码验证码", body, [user.email], "重置密码验证码", highlight=code, heading="重置密码")
        # Kept either way, and a mail that failed is answered the same: neither the wait nor the answer tells.
        email_codes.keep(key, code, KIND)
        return Response(status=status.HTTP_204_NO_CONTENT)


@method_decorator(csrf_protect, name="dispatch")
class ResetPasswordView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ResetRateThrottle]

    def post(self, request):
        data = Reset(data=request.data)
        data.is_valid(raise_exception=True)
        key, user = asked(data.validated_data), account(data.validated_data)
        # The guess is counted first, account or not, and outside any transaction (email_codes.matches).
        if not email_codes.matches(key, data.validated_data["email_code"], KIND) or user is None:
            raise ValidationError({"email_code": ["验证码不对或已过期，请重新获取"]})
        try:
            password_validation.validate_password(data.validated_data["password"], user)
        except DjangoValidationError as e:
            raise ValidationError({"password": list(e.messages)}) from None
        with transaction.atomic():
            # An email change or a competing reset must not leave an old code usable.
            if account(data.validated_data, lock=True) != user or not email_codes.matches(key, data.validated_data["email_code"], KIND):
                raise ValidationError({"email_code": ["验证码不对或已过期，请重新获取"]})
            user.set_password(data.validated_data["password"])
            user.must_change_password = False
            user.save(update_fields=["password", "must_change_password"])
            clear_others(user)
            email_codes.forget(key, KIND)
        body = f"你好，{user.name}：\n\nPhase 账号【{user.username}】的密码刚刚用邮箱验证码重置了。\n如果不是你本人操作，请尽快联系课题组管理员。"
        mail.send_quietly("[Phase] 密码已修改", body, [user.email], "密码修改提醒", link="/login", heading="密码已修改")
        return Response(status=status.HTTP_204_NO_CONTENT)
