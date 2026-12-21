"""The password check precedes a possible mailbox check. Only finish() authenticates the browser."""
import secrets

from django.conf import settings
from django.contrib.auth import login
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core import mail

from . import devices
from .login_audit import record_attempt
from .models import User
from .security_email import SecurityRate, consume, invalid_code, send_code, subject
from .serializers import MeSerializer

PENDING = "phase_pending_login"


def begin(request, user):
    if settings.LOGIN_DEVICE_VERIFICATION and user.email_verified_at and user.email:
        trusted = devices.trusted_browser(request, user)
        if not trusted:
            nonce = secrets.token_urlsafe()
            send_code(user, subject(user, session=nonce), "browser", user.email, "登录",
                      f"正在新浏览器上登录，设备为 {devices.browser_label(request)}。")
            request.session[PENDING] = [user.pk, nonce]
            return Response({"code": "verify_browser", "message": "请填写安全邮箱收到的验证码"},
                            status=403, headers={"Cache-Control": "no-store"})
        return finish(request, user, trusted=trusted)
    return finish(request, user)


def finish(request, user, *, trusted=None, remember=False):
    with transaction.atomic():
        current = User.objects.select_for_update().filter(pk=user.pk, is_active=True).first()
        if not current or subject(user) != subject(current) or (trusted and not devices.trusted_browser(request, current)):
            raise AuthenticationFailed("账号或浏览器授权已变化，请重新登录")
        request.session.pop(PENDING, None)
        login(request, current)
        response = Response(MeSerializer(current).data)
        if trusted or remember:
            devices.remember(request, response, current, trusted)
    record_attempt(request, user=current)
    if (settings.LOGIN_ALERTS_ENABLED and current.email_verified_at and current.email and not trusted
            and mail.enabled() and cache.add(f"login_alert_{current.pk}", True, 60)):
        body = (f"你的 Phase 账号【{current.username}】于 {timezone.localtime():%Y-%m-%d %H:%M} "
                f"在未信任的浏览器上登录，设备为 {devices.browser_label(request)}。\n"
                "如果不是本人操作，请尽快修改密码，并在「账号与安全」中退出其他设备。")
        mail.send_quietly("[Phase] 新登录提醒", body, [current.email], "登录提醒", heading="新登录提醒", link="/security")
    return response


class BrowserCode(serializers.Serializer):
    code = serializers.RegexField(r"\A[0-9]{6}\Z")
    remember = serializers.BooleanField(default=False)


class BrowserRate(SecurityRate):
    def get_cache_key(self, request, view):
        # Password-checked students share the campus IP, but not the pending account.
        pending = request.session.get(PENDING)
        return f"throttle_browser_{pending[0]}" if pending else super().get_cache_key(request, view)


@method_decorator(csrf_protect, name="dispatch")
class VerifyBrowser(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [BrowserRate]

    def post(self, request):
        data = BrowserCode(data=request.data)
        data.is_valid(raise_exception=True)
        pending = request.session.get(PENDING)
        if not pending:
            invalid_code()
        pk, nonce = pending
        with transaction.atomic():
            user = User.objects.select_for_update().filter(pk=pk, is_active=True, email_verified_at__isnull=False).first()
            matched = user and consume(subject(user, session=nonce), data.validated_data["code"], "browser")
        if not matched:
            if user:
                record_attempt(request, candidate=user.username)
            invalid_code()
        return finish(request, user, remember=data.validated_data["remember"])
