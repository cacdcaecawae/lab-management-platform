"""Short-lived, owner-only mailbox. No access to local files, shell, or arbitrary RPC."""
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core import modules
from core.exceptions import Conflict
from core.files import FileTooLarge

from . import magpie
from .models import CodexGrant, Handoff
from .views import PerGroup, digest, lock_for_ticket, require_secure

ONLINE = timedelta(seconds=10)
OFFLINE = timedelta(seconds=60)


def eligible(user, enabled):
    return ("handoff" in enabled and magpie.configured() and user.is_active
            and not user.pending and not user.must_change_password)


def devices(now):
    return Handoff.objects.filter(
        Q(seen_at__isnull=True) | Q(seen_at__gt=now - OFFLINE),
        expires_at__gt=now, key_issued_at=F("grant__issued_at"), grant__digest__isnull=False,
        grant__monthly_tokens__gt=0, grant__sync_pending=False, grant__unconfirmed_tokens__isnull=True,
        grant__policy=magpie.policy(),
        grant__group_id=F("grant__member__group_id"),
    )


def packet(data, key, limit):
    value = data.get(key) if isinstance(data, dict) else None
    if not isinstance(value, str) or not 40 <= len(value) <= limit or not re.fullmatch("[A-Za-z0-9_-]+", value):
        raise ValidationError("消息格式无效或过长")
    return value


class Owner(PerGroup):
    module_key = "handoff"
    parser_classes = [JSONParser]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not eligible(request.user, request.modules):
            raise NotFound()


class Devices(Owner):
    def get(self, request):
        now = timezone.now()
        rows = devices(now).filter(grant__member=request.user).order_by("expires_at")
        selected = request.query_params.get("device")
        since = request.query_params.get("since")
        result = []
        for row in rows:
            snapshot = row.snapshot if str(row.pk) == selected else ""
            version = digest(snapshot)[:24] if snapshot else ""
            result.append({
                "id": row.pk, "label": row.label, "expires_at": row.expires_at,
                "paired": bool(row.seen_at), "online": bool(row.seen_at and row.seen_at > now - ONLINE),
                "version": version, "snapshot": snapshot if version != since else "",
            })
        return Response(result)

    @transaction.atomic
    def post(self, request):
        label = request.data.get("label") if isinstance(request.data, dict) else None
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 32 or not label.isprintable():
            raise ValidationError("请填写 1 至 32 字的设备名称")
        lock_for_ticket(request, "handoff")
        grant = get_object_or_404(CodexGrant.objects.select_for_update(), member=request.user,
                                  group=request.user.group, monthly_tokens__gt=0, sync_pending=False,
                                  digest__isnull=False, issued_at__isnull=False, unconfirmed_tokens__isnull=True,
                                  policy=magpie.policy())
        now = timezone.now()
        Handoff.objects.filter(Q(expires_at__lte=now) | Q(seen_at__lte=now - OFFLINE)).delete()
        grant.handoff_set.exclude(key_issued_at=grant.issued_at).delete()
        if grant.handoff_set.count() >= 4:
            raise Conflict("最多同时连接四台电脑，请先断开不用的设备")
        ticket = secrets.token_urlsafe(32)
        row = Handoff.objects.create(grant=grant, label=label.strip(), key_issued_at=grant.issued_at,
                                     credential=digest(ticket), expires_at=now + timedelta(minutes=2))
        return Response({"id": row.pk, "ticket": ticket, "expires_at": row.expires_at}, status=201)


class Device(Owner):
    @transaction.atomic
    def post(self, request, pk):
        command = packet(request.data, "command", 8192)
        row = get_object_or_404(devices(timezone.now()).select_for_update(of=("self",)), pk=pk,
                                grant__member=request.user)
        now = timezone.now()
        if not row.seen_at or row.seen_at <= now - ONLINE:
            raise Conflict("电脑没有连接，请检查本机状态")
        if row.pending_until and row.pending_until > now:
            raise Conflict("上一条操作仍在等待电脑接收")
        row.pending, row.pending_until = command, now + ONLINE
        row.save(update_fields=["pending", "pending_until"])
        return Response(status=202)

    def delete(self, request, pk):
        get_object_or_404(Handoff, pk=pk, grant__member=request.user, grant__group=request.user.group).delete()
        return Response(status=204)


class Connector(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]

    @transaction.atomic
    def post(self, request, pk):
        require_secure(request)
        match = re.fullmatch(r"Bearer ([\w-]{43})", request.headers.get("Authorization", ""), re.ASCII)
        if not match:
            raise PermissionDenied()
        if int(request.META.get("CONTENT_LENGTH") or 0) > 34 * 1024:
            raise FileTooLarge("电脑接续消息过长")
        row = devices(timezone.now()).select_related("grant__member").select_for_update(of=("self",)).filter(
            pk=pk, credential=digest(match[1]),
        ).first()
        now = timezone.now()
        if not row or row.expires_at <= now or not eligible(row.grant.member, modules.for_user(row.grant.member)):
            raise PermissionDenied()
        data = request.data
        if not isinstance(data, dict):
            raise ValidationError("请求格式无效")
        if row.seen_at is None:
            if data != {"claim": True}:
                raise PermissionDenied()
            token = secrets.token_urlsafe(32)
            row.credential = digest(token)
            row.expires_at = now + timedelta(hours=4)
            changed = ["credential", "expires_at"]
            user = row.grant.member
            result = {"token": token, "member": f"{user.display_name} ({user.username})", "label": row.label,
                      "model": settings.PHASE_CODEX_MODELS[0].split("/")[-1]}
        elif data == {"close": True}:
            row.delete()
            return Response(status=204)
        else:
            changed = []
            if "snapshot" in data:
                row.snapshot = packet(data, "snapshot", 32768)
                changed.append("snapshot")
            elif data:
                raise ValidationError("请求格式无效")
            result = {"command": row.pending if row.pending_until and row.pending_until > now else ""}
            if row.pending:
                row.pending, row.pending_until = "", None
                changed.extend(["pending", "pending_until"])
        # Do not rewrite the encrypted snapshot on an unchanged heartbeat.
        if changed or not row.seen_at or now - row.seen_at >= timedelta(seconds=4):
            row.seen_at = now
            row.save(update_fields=[*changed, "seen_at"])
        return Response(result, headers={"Cache-Control": "private, no-store"})
