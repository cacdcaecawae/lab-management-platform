"""Password first. Only finish() authenticates a browser, even when it has signed in before."""
import secrets
import time

from django.conf import settings
from django.contrib.auth import login
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import two_factor
from .devices import SecurityRate, browser_label
from .login_audit import record_attempt, source_address
from .models import User
from .serializers import MeSerializer

PENDING = "phase_pending_login"
LIFETIME = 300
ATTEMPTS = 5
# Without a per-account limit across sign-ins, 12 guesses a minute would find a code within days.
FAILURES, PAUSE = 10, 900
LOCKED = {"code": "two_factor_locked", "message": f"动态码连续错误 {FAILURES} 次，请 {PAUSE // 60} 分钟后再试"}


def begin(request, user):
    if user.two_factor_enabled:
        request.session.flush()
        nonce = secrets.token_urlsafe()
        request.session[PENDING] = [user.pk, nonce, two_factor.stamp(user), time.time() + LIFETIME]
        # Copies of the same session share one attempt budget, including concurrent requests.
        cache.set("phase_login_" + nonce, ATTEMPTS, LIFETIME)
        return Response({"code": "two_factor_required", "message": "请填写身份验证器中的动态码"},
                        status=403, headers={"Cache-Control": "no-store"})
    with transaction.atomic():
        current = User.objects.select_for_update().filter(pk=user.pk, is_active=True).first()
        if not current or two_factor.stamp(user) != two_factor.stamp(current):
            raise AuthenticationFailed("账号已变化，请重新登录")
        return finish(request, current)


def finish(request, user, *, recovered=False):
    request.session.pop(PENDING, None)
    login(request, user)
    record_attempt(request, user=user)
    return LoginResponse(request, user, recovered)


class LoginResponse(Response):
    def __init__(self, request, user, recovered):
        super().__init__(MeSerializer(user).data, headers={"Cache-Control": "no-store"})
        self.user = user
        self.notices = []
        if recovered:
            left = len(user.recovery_hashes)
            self.data["recovery_codes_remaining"] = left
            self.notices.append(("已使用恢复码登录", f"您刚刚使用了一次恢复码，还剩 {left} 个。"))
        # This per-account cookie suppresses a notification. It never authorizes a request.
        cookie = "phase_seen_" + salted_hmac("phase.seen", str(user.pk)).hexdigest()[:20]
        age = 365 * 86400
        if request.get_signed_cookie(cookie, default="", max_age=age) == "1":
            return
        self.set_signed_cookie(cookie, "1", max_age=age, path="/api/auth/login/",
                               httponly=True, secure=settings.SESSION_COOKIE_SECURE, samesite="Lax")
        if settings.LOGIN_ALERTS_ENABLED:
            self.notices.append(("新设备登录提醒",
                                 f"您的账号于 {timezone.localtime():%Y-%m-%d %H:%M} 在新浏览器上登录。\n"
                                 f"登录设备：{browser_label(request)}\n登录 IP：{source_address(request) or '未知'}\n"
                                 "如有异常，请修改密码并在「账号与安全」中退出其他设备。"))

    def close(self):
        # WSGI has already sent the session cookie. A slow SMTP server cannot delay the login response.
        try:
            if not self.closed:
                for title, message in self.notices:
                    two_factor.notify(self.user, title, message)
        finally:
            super().close()


class VerificationRate(SecurityRate):
    def get_cache_key(self, request, view):
        pending = request.session.get(PENDING)
        return f"throttle_otp_{pending[0]}" if pending else super().get_cache_key(request, view)


@method_decorator(csrf_protect, name="dispatch")
class VerifyLogin(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [VerificationRate]

    def post(self, request):
        pending = request.session.get(PENDING)
        if pending:
            pk, nonce, stamp, until = pending
            key, failed = "phase_login_" + nonce, f"phase_otp_failures_{pk}"
            with transaction.atomic():
                user = User.objects.select_for_update().filter(pk=pk, is_active=True).first()
                ttl = until - time.time()
                attempts = cache.get(key, 0)
                if ttl > 0 and attempts and user and user.two_factor_enabled and stamp == two_factor.stamp(user):
                    failures = cache.get(failed, 0)
                    if failures >= FAILURES:
                        return Response(LOCKED, status=429)
                    code = request.data.get("code") if isinstance(request.data, dict) else None
                    method = two_factor.consume(user, code)
                    if method:
                        cache.delete_many([key, failed])
                        return finish(request, user, recovered=method == "recovery")
                    record_attempt(request, candidate=user.username)
                    cache.set(failed, failures + 1, PAUSE)
                    if failures + 1 == FAILURES:
                        two_factor.notify(user, "动态码连续输错",
                                          f"{timezone.localtime():%Y-%m-%d %H:%M} 有人输对了您的密码，但连续 {FAILURES} 次"
                                          f"输错动态码，网页登录暂停 {PAUSE // 60} 分钟。\n如有异常，请修改密码。")
                        return Response(LOCKED, status=429)
                    if attempts > 1:
                        cache.set(key, attempts - 1, ttl)
                        return Response({"code": "invalid_two_factor", "message": "动态码或恢复码无效，请重试"},
                                        status=400)
                cache.delete(key)
            request.session.pop(PENDING, None)
        return Response({"code": "two_factor_expired", "message": "请重新输入账号和密码"}, status=403)
