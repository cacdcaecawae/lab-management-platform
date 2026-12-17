from django.conf import settings
from django.db import transaction
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from core import ai_service, audit, modules
from core.exceptions import Conflict
from core.permissions import IsSuperuser


class Selection(serializers.Serializer):
    revision = serializers.IntegerField(min_value=0)
    enabled = serializers.ListField(child=serializers.ChoiceField(choices=list(modules.MODULES)), allow_null=True)

    def validate_enabled(self, value):
        if value is None:
            return None
        if len(set(value)) != len(value):
            raise serializers.ValidationError("功能不能重复选择")
        if "handoff" in value and "codex" not in value:
            raise serializers.ValidationError("手机接续需要同时开放本地 Codex")
        return sorted(value)


def panel(row):
    service = ai_service.current()
    local = set(service.codex_groups)
    configured = bool(local) and modules.codex_configured()
    status = {
        "ai": modules.web_configured() and (not service.managed or bool(service.web_groups)),
        "codex": configured,
        "handoff": configured and bool(local.intersection(service.handoff_groups)),
    }
    return Response({
        "revision": row.revision, "enabled": row.enabled, "defaults": sorted(modules.defaults()),
        "compact_default": settings.PHASE_AI_MODE in {"ai", "ai-reports"},
        "modules": [{"key": key, "label": label, "configured": status.get(key, True)}
                    for key, label in modules.MODULES.items()],
    }, headers={"Cache-Control": "no-store"})


class ModulesView(APIView):
    permission_classes = [IsSuperuser]

    def get(self, request):
        return panel(ai_service.site())

    @transaction.atomic
    def put(self, request):
        data = Selection(data=request.data)
        data.is_valid(raise_exception=True)
        row = modules.lock_settings()
        if data.validated_data["revision"] != row.revision:
            raise Conflict("其他运维已修改开放范围，请重新加载后再保存", code="modules_changed")
        previous = row.enabled
        row.enabled = data.validated_data["enabled"]
        row.revision += 1
        row.changed_by = request.user
        row.save()
        if previous != row.enabled:
            audit.record(request.user, "modules", before=selection(previous), after=selection(row.enabled))
        return panel(row)


def selection(keys):
    value = "跟随部署" if keys is None else "、".join(modules.MODULES.get(k, k) for k in keys) or "全部关闭"
    return {"开放功能": value}
