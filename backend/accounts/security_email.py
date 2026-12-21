"""Mailbox ownership. A challenge binds the intended change, not just the address that receives mail."""
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, Throttled, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from core import audit, mail
from core.exceptions import Conflict, MailFailed

from . import email_codes
from .devices import SecurityView, clear_others
from .models import User


class SecurityRate(UserRateThrottle):
    scope = "account_security"
    rate = "12/min"


def subject(user, address="", session=""):
    # An address or password changed during a challenge makes the old code unusable.
    return salted_hmac("phase.email", f"{user.pk}\n{user.username}\n{user.password}\n{user.email}\n"
                       f"{user.email_verified_at}\n{address}\n{session}").hexdigest()


def send_code(user, key, kind, address, title, detail):
    if not mail.enabled():
        raise Conflict("邮件服务未开启，请联系运维", code="mail_off")
    # Limit by account and purpose, even when the proposed address or browser changes.
    cooldown = f"security_mail_{user.pk}_{kind}"
    if not cache.add(cooldown, True, email_codes.COOLDOWN):
        raise Throttled(detail="刚发过验证码，请一分钟后再试")
    code = email_codes.fresh()
    body = (f"你正在为 Phase 账号【{user.username}】{title}。{detail}\n\n{code}\n\n"
            f"验证码 {email_codes.TTL // 60} 分钟内有效。请勿转发或告诉他人，包括管理员。"
            "如果不是你本人操作，请立即修改密码并检查登录设备。")
    if not mail.send_quietly(f"[Phase] {title}验证码", body, [address], title, highlight=code, heading=title):
        cache.delete(cooldown)
        raise MailFailed("验证码没有发出去，请稍后重试或联系运维")
    email_codes.keep(key, code, kind)


def consume(key, code, kind):
    """Call with the account row locked. Raise errors only after committing the failed guess."""
    if not email_codes.matches(key, code, kind):
        return False
    email_codes.forget(key, kind)
    return True


def invalid_code():
    raise ValidationError({"code": ["验证码不对或已过期，请重新获取"]})


def set_address(user, address, current=None):
    old = user.email
    user.email = address
    user.email_verified_at = timezone.now()
    user.save(update_fields=["email", "email_verified_at"])
    if old.lower() != address.lower():
        clear_others(user, current)
        email_codes.forget(f"{user.username}\n{old}", "reset")
        if old:
            transaction.on_commit(lambda: mail.send_quietly(
                "[Phase] 安全邮箱已更换", f"账号【{user.username}】的安全邮箱已更换。如果不是本人操作，请立即联系运维。",
                [old], "邮箱变更通知", heading="安全邮箱已更换"))


class AddressStep(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    step = serializers.ChoiceField(choices=("start", "old", "new"))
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
            user = User.objects.select_for_update().get(pk=request.user.pk)
            if not user.is_active or user.must_change_password or user.password != request.user.password:
                raise PermissionDenied("账号已变化，请重新登录")
            same = address.lower() == user.email.lower()
            if same and user.email_verified_at:
                raise ValidationError({"email": ["当前邮箱已验证"]})
            if same:
                address = user.email
            changing = bool(user.email and not same)
            key = subject(user, address, request.session.session_key)
            if step == "start":
                if not user.check_password(args["password"]):
                    raise ValidationError({"password": ["当前密码不正确"]})
            elif step == "old":
                matched = changing and consume(key, args["code"], "email_old")
            else:
                matched = consume(key, args["code"], "email_new")
                if matched:
                    set_address(user, address, request.session.session_key)
                    return Response(status=204)
        if step != "start" and not matched:
            invalid_code()
        if changing and step == "start":
            send_code(user, key, "email_old", user.email, "更换安全邮箱", f"准备换绑至 {address}，请先确认原邮箱。")
            return Response({"step": "old"})
        send_code(user, key, "email_new", address, "验证安全邮箱", "确认后，此地址将用于账号安全通知。")
        return Response({"step": "new"})


def authorize_recovery(actor, user, address):
    if not user.is_active or user.pending or not user.email or user.email.lower() == address.lower():
        raise ValidationError({"email": ["请选择有原邮箱的在籍账号，并填写不同的新地址"]})
    send_code(user, subject(user, address), "email_recover", address, "更换绑定邮箱",
              "请在登录页选择「无法使用原邮箱？」，填写账号、Phase 登录密码、新邮箱和下方验证码。")
    audit.record(actor, "email_recovery", target=user, modified=["已核验身份并发送恢复验证码"])
    mail.send_quietly("[Phase] 已申请更换绑定邮箱", f"运维人员已收到账号【{user.username}】的邮箱更换申请。"
                      "当前邮箱尚未更改。如非本人申请，请立即联系运维。", [user.email], "邮箱恢复提醒")


class RecoveryApproval(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(trim_whitespace=False)
    verified = serializers.BooleanField()

    def validate(self, attrs):
        if not attrs["verified"]:
            raise serializers.ValidationError("请先线下核验成员身份")
        if not self.context["request"].user.check_password(attrs["password"]):
            raise serializers.ValidationError({"password": ["运维密码不正确"]})
        return attrs


class RecoveryForm(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField(max_length=254)
    code = serializers.RegexField(r"\A[0-9]{6}\Z")
    password = serializers.CharField(trim_whitespace=False)


@method_decorator(csrf_protect, name="dispatch")
class RecoverEmail(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [SecurityRate]

    def post(self, request):
        data = RecoveryForm(data=request.data)
        data.is_valid(raise_exception=True)
        args = data.validated_data
        with transaction.atomic():
            user = User.objects.select_for_update().filter(username=args["username"], is_active=True).first()
            if user and consume(subject(user, args["email"]), args["code"], "email_recover"):
                if user.check_password(args["password"]):
                    set_address(user, args["email"])
                    audit.record(user, "email_recovery", target=user, modified=["本人已确认新邮箱"])
                    return Response(status=204)
        raise ValidationError("请检查账号、登录密码、新邮箱和验证码。验证码已使用或过期时，请联系运维人员重新发送。")
