"""Operations-only review of a member's interrupted automatic grant."""
from django.db import transaction
from django.db.models import F
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from core import ai_service, audit
from core.exceptions import Conflict
from core.permissions import IsSuperuser

from . import shared
from .models import CodexGrant
from .views import PerGroup


def holds():
    return CodexGrant.objects.filter(
        first_use__in=shared.REVIEW, sync_pending=True, member__is_active=True, member__pending=False,
        member__must_change_password=False, member__group_id=F("group_id"), group_id__in=ai_service.current().groups,
    ).select_related("member", "group")


class FirstUseHolds(PerGroup):
    permission_classes = [IsSuperuser]

    def get(self, request):
        if shared.restore_pending():
            return Response([])
        return Response([
            {"id": g.pk, "member": g.member.display_name, "group": g.group.name,
             "stage": g.first_use, "label": g.label, "revision": g.changed_at.isoformat()}
            for g in holds().order_by("group_id", "member_id") if shared.recovery(g)
        ])


class ConfirmFirstUse(PerGroup):
    permission_classes = [IsSuperuser]

    @transaction.atomic
    def post(self, request, pk):
        data = request.data
        if not isinstance(data, dict) or data.get("confirmed") is not True:
            raise ValidationError("请先确认网关没有在途写入和重复记录。")
        grant = holds().select_for_update(of=("self",)).filter(pk=pk).first()
        if not grant:
            raise NotFound()
        if data.get("revision") != grant.changed_at.isoformat():
            raise Conflict("开通状态已变化，请刷新后核对。")
        shared.reconcile(grant, checked=True)
        grant.save()
        audit.record(request.user, "first_use", target=grant.member, before={"首次开通": "待核对"},
                     after={"首次开通": "可重试"})
        return Response({"ok": True})
