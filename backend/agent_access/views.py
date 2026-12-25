"""The member's side: confirm who they are, let a client in, see what is connected and end it."""
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from accounts import two_factor
from accounts.devices import SecurityRate, SecurityView, locked_account

from . import keys
from .models import AgentKey


class AgentView(SecurityView):
    def check_permissions(self, request):
        super().check_permissions(request)
        if not keys.allowed(request.user):
            raise NotFound(code="module_disabled")


class Connections(AgentView):
    def get(self, request):
        rows = AgentKey.objects.filter(member=request.user, expires_at__gt=timezone.now()).exclude(seen_at=None)
        return Response([{
            "id": row.pk, "client": row.get_client_display(), "computer": row.computer, "created_at": row.created_at,
            "seen_at": row.seen_at, "expires_at": row.expires_at,
        } for row in rows.order_by("-seen_at")], headers={"Cache-Control": "no-store"})


class Connection(AgentView):
    def delete(self, request, pk):
        get_object_or_404(AgentKey, pk=pk, member=request.user).delete()
        return Response(status=204)


class Confirm(serializers.Serializer):
    password = serializers.CharField(trim_whitespace=False)
    code = serializers.CharField(required=False)


class NewCode(AgentView):
    """The key lives for 90 days, skips two-factor and outlives the web login: asked like a change of email."""

    throttle_classes = [SecurityRate]

    def post(self, request):
        if not (request.is_secure() or settings.DEBUG):
            raise PermissionDenied("请使用 HTTPS 地址")
        data = Confirm(data=request.data)
        data.is_valid(raise_exception=True)
        with transaction.atomic():
            user = locked_account(request)
            two_factor.check_owner(user, data.validated_data["password"], data.validated_data.get("code"), allow_recovery=False)
            code = keys.new_code(user)  # after the check, which may store a newer hash of the same password
        return Response({"code": code}, headers={"Cache-Control": "no-store"})


class Computer(serializers.Serializer):
    code = serializers.RegexField(r"\A[A-Za-z0-9_-]{43}\Z")
    client = serializers.ChoiceField(AgentKey.Client.choices)
    computer = serializers.CharField(max_length=64)

    def validate_computer(self, value):
        if not value.isprintable():
            raise serializers.ValidationError("电脑名称不可用")
        return value


@require_GET
def script(request, name):
    """What the copied prompt runs (setup/), the same for everybody: address, code and client come as arguments."""
    text = (Path(__file__).parent / "setup" / name).read_text("utf-8")
    return HttpResponse(text, content_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-cache"})


@csrf_exempt
@require_POST
def connect(request):
    """Called once by the setup script: the key on the first line, the member's name on the second."""
    def text(body, status=200):
        return HttpResponse(body + "\n", status=status, content_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-store"})

    if not (request.is_secure() or settings.DEBUG):
        return text("请使用 HTTPS 地址", 403)
    data = Computer(data=request.POST)
    if not data.is_valid():
        return text("接入命令不完整，请回 Phase 重新复制提示词", 400)
    found = keys.redeem(**data.validated_data)
    if not found:
        return text("接入码已用过或已过期，请回 Phase 重新复制提示词", 400)
    user, token = found
    return text(f"{token}\n{user.display_name}")
