"""Website sessions only. A remote sign-out deletes the session the API and Codex relay actually check."""
from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core import mail

from .models import LoginEvent, User, WebDevice

COOKIE = "phase_browser"
TRUST_DAYS = 30


def browser_label(request):
    agent = request.headers.get("User-Agent", "")
    browsers = {"Edg/": "Edge", "Firefox/": "Firefox", "FxiOS/": "Firefox", "Chrome/": "Chrome",
                "CriOS/": "Chrome", "Safari/": "Safari"}
    browser = next((name for key, name in browsers.items() if key in agent), "浏览器")
    os = next((name for name in ("Android", "iPhone", "iPad", "Windows", "Macintosh", "Linux") if name in agent), "")
    return f"{browser} · {os.replace('Macintosh', 'macOS')}" if os else browser


def active_devices(user):
    now = timezone.now()
    return user.web_devices.filter(Q(session__expire_date__gt=now) | Q(trusted_until__gt=now))


def track_login(sender, request, user, **kwargs):
    # Django can flush a different account's session instead of cycling the key.
    if not request.session.session_key:
        request.session.create()
    user.web_devices.exclude(pk__in=active_devices(user)).delete()
    WebDevice.objects.update_or_create(session_id=request.session.session_key, defaults={
        "user": user, "label": browser_label(request), "signed_in_at": timezone.now(), "trusted_until": None,
    })


def trust_salt(user):
    return f"browser:{user.pk}:{user.get_session_auth_hash()}:{user.email_verified_at}"


def trusted_browser(request, user):
    token = request.get_signed_cookie(COOKIE, default="", salt=trust_salt(user), max_age=TRUST_DAYS * 86400)
    if token:
        return user.web_devices.filter(pk=token, trusted_until__gt=timezone.now()).first()


def remember(request, response, user, previous=None):
    # Reusing a trusted browser never prolongs the original 30-day window.
    now = timezone.now()
    until = previous.trusted_until if previous else now + timedelta(days=TRUST_DAYS)
    if previous:
        user.web_devices.filter(pk=previous.pk).update(trusted_until=None)
    device = user.web_devices.get(session_id=request.session.session_key)
    device.trusted_until = until
    device.save(update_fields=["trusted_until"])
    response.set_signed_cookie(COOKIE, str(device.pk), salt=trust_salt(user), max_age=int((until - now).total_seconds()),
                               httponly=True, secure=settings.SESSION_COOKIE_SECURE, samesite="Lax")


def revoke(devices):
    rows = list(devices.values_list("pk", "session_id"))
    if rows:
        WebDevice.objects.filter(pk__in=[pk for pk, _ in rows]).delete()
        Session.objects.filter(pk__in=[key for _, key in rows if key]).delete()


def clear_others(user, current=None):
    rows = user.web_devices.all()
    if current:
        rows = rows.exclude(session_id=current)
        user.web_devices.filter(session_id=current).update(trusted_until=None)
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
        for row in active_devices(user).select_related("session").order_by("-signed_in_at"):
            devices.append({
                "id": row.pk, "name": row.label, "signed_in_at": row.signed_in_at,
                "current": bool(row.session_id and row.session_id == request.session.session_key),
                "active": bool(row.session and row.session.expire_date > now),
                "trusted_until": row.trusted_until if row.trusted_until and row.trusted_until > now else None,
            })
        history = []
        if settings.LOGIN_AUDIT_ENABLED:
            history = list(LoginEvent.objects.filter(user=user, at__gte=now - timedelta(days=180))
                           .values("at", "ip", "outcome")[:20])
        return Response({
            "email": user.email, "verified": bool(user.email_verified_at), "mail_enabled": mail.enabled(),
            "device_verification": settings.LOGIN_DEVICE_VERIFICATION, "alerts": settings.LOGIN_ALERTS_ENABLED,
            "devices": devices, "audit_enabled": settings.LOGIN_AUDIT_ENABLED, "history": history,
        }, headers={"Cache-Control": "no-store"})


class SignOut(serializers.Serializer):
    device = serializers.UUIDField(required=False)
    all_others = serializers.BooleanField(required=False)
    forget_current = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if sum(map(bool, attrs.values())) != 1:
            raise serializers.ValidationError("请选择要退出的设备")
        return attrs


class RemoteLogout(SecurityView):
    @transaction.atomic
    def post(self, request):
        data = SignOut(data=request.data)
        data.is_valid(raise_exception=True)
        user = User.objects.select_for_update().get(pk=request.user.pk)
        current = request.session.session_key
        if data.validated_data.get("forget_current"):
            user.web_devices.filter(session_id=current).update(trusted_until=None)
            response = Response(status=204)
            response.delete_cookie(COOKIE, samesite="Lax")
            return response
        others = user.web_devices.exclude(session_id=current)
        if device := data.validated_data.get("device"):
            others = others.filter(pk=device)
            if not others.exists():
                raise NotFound("没有找到其他登录设备")
        revoke(others)
        return Response(status=204)
