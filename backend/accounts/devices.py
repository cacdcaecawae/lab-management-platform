"""Website sessions only. A remote sign-out deletes the session the API and Codex relay actually check."""
from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from core import mail

from .models import LoginEvent, User, WebDevice


class SecurityRate(UserRateThrottle):
    scope = "account_security"
    rate = "12/min"


def locked_account(request):
    user = User.objects.select_for_update().get(pk=request.user.pk)
    if (not user.is_active or user.must_change_password or user.password != request.user.password
            or user.totp_enabled_at != request.user.totp_enabled_at):
        raise PermissionDenied("账号已变化，请重新登录")
    return user


def browser_label(request):
    agent = request.headers.get("User-Agent", "")
    browsers = {"Edg/": "Edge", "Firefox/": "Firefox", "FxiOS/": "Firefox", "Chrome/": "Chrome",
                "CriOS/": "Chrome", "Safari/": "Safari"}
    browser = next((name for key, name in browsers.items() if key in agent), "浏览器")
    os = next((name for name in ("Android", "iPhone", "iPad", "Windows", "Macintosh", "Linux") if name in agent), "")
    return f"{browser} · {os.replace('Macintosh', 'macOS')}" if os else browser


def active_devices(user):
    return user.web_devices.filter(session__expire_date__gt=timezone.now())


def track_login(sender, request, user, **kwargs):
    # Django can flush a different account's session instead of cycling the key.
    if not request.session.session_key:
        request.session.create()
    user.web_devices.exclude(pk__in=active_devices(user)).delete()
    WebDevice.objects.update_or_create(session_id=request.session.session_key, defaults={
        "user": user, "label": browser_label(request), "signed_in_at": timezone.now(),
    })


def revoke(devices):
    keys = list(devices.values_list("session_id", flat=True))
    Session.objects.filter(pk__in=keys).delete()


def clear_others(user, current=None):
    rows = user.web_devices.all()
    if current:
        rows = rows.exclude(session_id=current)
    revoke(rows)


class SecurityView(APIView):
    permission_classes = [IsAuthenticated]

    def check_permissions(self, request):
        super().check_permissions(request)
        if request.user.must_change_password:
            raise PermissionDenied("请先修改初始密码", code="password_change_required")


class SecurityOverview(SecurityView):
    def get(self, request):
        user = request.user
        now = timezone.now()
        devices = []
        for row in active_devices(user).order_by("-signed_in_at"):
            devices.append({
                "id": row.pk, "name": row.label, "signed_in_at": row.signed_in_at,
                "current": row.session_id == request.session.session_key,
            })
        history = []
        if settings.LOGIN_AUDIT_ENABLED:
            history = list(LoginEvent.objects.filter(user=user, at__gte=now - timedelta(days=180))
                           .values("at", "ip", "outcome")[:20])
        return Response({
            "email": user.email, "verified": bool(user.email_verified_at), "mail_enabled": mail.enabled(),
            "two_factor_enabled": user.two_factor_enabled, "recovery_codes_remaining": len(user.recovery_hashes),
            "devices": devices, "audit_enabled": settings.LOGIN_AUDIT_ENABLED, "history": history,
        }, headers={"Cache-Control": "no-store"})


class SignOut(serializers.Serializer):
    device = serializers.UUIDField(required=False)
    all_others = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if sum(map(bool, attrs.values())) != 1:
            raise serializers.ValidationError("请选择要退出的设备")
        return attrs


class RemoteLogout(SecurityView):
    @transaction.atomic
    def post(self, request):
        data = SignOut(data=request.data)
        data.is_valid(raise_exception=True)
        user = locked_account(request)
        others = active_devices(user).exclude(session_id=request.session.session_key)
        if device := data.validated_data.get("device"):
            others = others.filter(pk=device)
            if not others.exists():
                raise NotFound("没有找到其他登录设备")
        revoke(others)
        return Response(status=204)
