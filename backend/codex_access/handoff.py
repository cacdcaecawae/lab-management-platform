"""Private computer enrollment. Device credentials never grant access to a model."""
import re
import secrets
from datetime import timedelta

from cryptography.fernet import InvalidToken
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from accounts.models import User
from core import ai_service, modules
from core.exceptions import Conflict

from .models import DeviceTicket, Handoff, revoke_devices
from .views import PerGroup, digest

CLAIM_WINDOW = timedelta(minutes=2)
TICKET_WINDOW = timedelta(seconds=30)
HEARTBEAT = 10


def eligible(device):
    user = device.member
    return (device.group_id == user.group_id and user.is_active and not user.pending
            and not user.must_change_password and "handoff" in modules.for_user(user))


def cipher(device):
    return ai_service.cipher(f"{device.group_id}:{device.member_id}:{device.pk}", "device")


def label(data):
    value = data.get("label") if isinstance(data, dict) else None
    if not isinstance(value, str) or not value.isprintable() or not 1 <= len(value.strip()) <= 32:
        raise ValidationError("请填写 1 至 32 字的设备名称")
    return value.strip()


def info(device):
    online = device.online and device.seen_at and device.seen_at > timezone.now() - timedelta(seconds=HEARTBEAT * 2)
    return {"id": device.pk, "label": device.label, "seen_at": device.seen_at, "online": bool(online)}


def owned(user):
    return Handoff.objects.filter(member=user, group_id=user.group_id, credential__isnull=False)


def ticket_digest(session, ticket):
    return digest(f"{session}:{ticket}")


class Owner(PerGroup):
    module_key = "handoff"
    parser_classes = [JSONParser]


class Devices(Owner):
    def get(self, request):
        return Response([info(device) for device in owned(request.user).exclude(seen_at=None).order_by("requested_at")])

    @transaction.atomic
    def post(self, request):
        data = request.data
        name = label(data)
        challenge = data.get("challenge")
        if (type(data.get("owner")) is not int or not isinstance(challenge, str)
                or not re.fullmatch(r"[0-9a-f]{64}", challenge)):
            raise ValidationError("请重新从配置助手打开授权页")
        if data["owner"] != request.user.pk:
            raise Conflict("登录账号已切换，请重新确认")
        # Serialize issuance with disabling the feature or transferring the owner.
        row = modules.lock_settings()
        if "handoff" not in modules.for_group(request.user.group_id, row.enabled):
            raise NotFound(code="module_disabled")
        user = get_object_or_404(User.objects.select_for_update(), pk=request.user.pk, group_id=request.user.group_id,
                                 is_active=True, must_change_password=False, pending=False)
        revoke_devices(Handoff.objects.filter(seen_at=None, requested_at__lte=timezone.now() - CLAIM_WINDOW))
        if Handoff.objects.filter(challenge=challenge).exists():
            raise Conflict("这次授权已提交")
        device = Handoff.objects.create(member=user, group_id=user.group_id, label=name, challenge=challenge)
        return Response({"id": device.pk}, status=201)


class Device(Owner):
    @transaction.atomic
    def patch(self, request, pk):
        device = get_object_or_404(owned(request.user).select_for_update(), pk=pk)
        device.label = label(request.data)
        device.save(update_fields=["label"])
        return Response(info(device))

    def delete(self, request, pk):
        if not revoke_devices(owned(request.user).filter(pk=pk)):
            raise NotFound()
        return Response(status=204)


class Connect(Owner):
    @transaction.atomic
    def post(self, request, pk):
        device = get_object_or_404(owned(request.user).select_for_update(), pk=pk)
        try:
            key = cipher(device).decrypt(device.sealed_key.encode()).decode()
        except InvalidToken:
            raise Conflict("请撤销设备，再从配置助手重新授权") from None
        ticket = secrets.token_urlsafe(32)
        now = timezone.now()
        DeviceTicket.objects.filter(expires_at__lte=now).delete()
        DeviceTicket.objects.create(device=device, digest=ticket_digest(request.session.session_key, ticket),
                                    expires_at=now + TICKET_WINDOW)
        return Response({"ticket": ticket, "key": key})


class Claim(PerGroup):
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""))
        if not match:
            raise PermissionDenied()
        self.proof = digest(match[1])

    @transaction.atomic
    def post(self, request):
        device = Handoff.objects.select_for_update(of=("self",)).select_related("member").filter(
            challenge=self.proof, credential=None, requested_at__gt=timezone.now() - CLAIM_WINDOW,
        ).first()
        if not device or not eligible(device) or device.requested_at <= timezone.now() - CLAIM_WINDOW:
            return Response(status=202)
        token, key = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        device.credential = digest(token)
        device.sealed_key = cipher(device).encrypt(key.encode()).decode()
        device.save(update_fields=["credential", "sealed_key"])
        user = device.member
        return Response({"id": device.pk, "token": token, "key": key, "label": device.label,
                         "member": f"{user.display_name} ({user.username})"})

    def delete(self, request):
        revoke_devices(Handoff.objects.filter(credential=self.proof))
        return Response(status=204)
