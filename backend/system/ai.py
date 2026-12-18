from dataclasses import replace
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, Throttled, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import ResearchGroup
from core import ai_gateway, ai_service, audit, modules
from core.ai_service import LOCAL, Service
from core.exceptions import Conflict
from core.permissions import IsActiveMember, IsSupervisor, IsSuperuser

from . import ai_checks
from .models import AIProbe

INTERVALS = (5, 15, 30, 60)


def many(pattern, length=128):
    return serializers.ListField(child=serializers.RegexField(rf"^{pattern}\Z", max_length=length), max_length=100)


def credential():
    return serializers.RegexField(r"^[!-~]+\Z", max_length=512, allow_blank=True, allow_null=True, write_only=True)


class Configuration(serializers.Serializer):
    url = serializers.CharField(max_length=300)
    unified = serializers.BooleanField(default=False)
    web_key = credential()
    admin_key = credential()
    models = many(ai_checks.MODEL)
    codex_models = many(ai_checks.QUALIFIED)
    pool = serializers.CharField(max_length=128, allow_blank=True)
    search = serializers.BooleanField()
    web_groups = many(r"[0-9]+", 20)
    codex_groups = many(r"[0-9]+", 20)
    handoff_groups = many(r"[0-9]+", 20)

    def to_internal_value(self, data):
        if isinstance(data, dict) and data.get("unified") is True:
            data = {**data, "codex_models": data.get("models"), "codex_groups": data.get("web_groups")}
        return super().to_internal_value(data)

    def validate_url(self, value):
        try:
            return ai_gateway.normalize(value)
        except ValueError:
            raise ValidationError("请使用同机地址，或填写公网 IP 或域名。异机只支持 HTTPS，可附端口和 /v1。") from None

    def validate_pool(self, value):
        if value.startswith(("!", "@")) or not value.isprintable():
            raise ValidationError("请选择单个账号组，不带 @ 或 ! 前缀")
        return value

    def validate(self, data):
        old = self.context["service"]
        if old.unified and not data["unified"]:
            raise ValidationError("本站已使用统一额度，请刷新页面")
        if data["unified"]:
            if data["models"] != data["codex_models"] or data["web_groups"] != data["codex_groups"]:
                raise ValidationError("网页和本地应使用相同的模型和课题组")
            data["group_models"] = old.group_models
        for field, url in (("web_key", old.url), ("admin_key", old.codex_url)):
            if data[field] == "" and getattr(old, field):
                if data["url"] != url:
                    raise ValidationError({field: "地址已变更，请重新输入或清除原密钥"})
                data[field] = getattr(old, field)
            data[field] = data[field] or ""
        if data["web_key"] and data["web_key"] == data["admin_key"]:
            raise ValidationError("调用密钥和管理密钥不能相同")
        for field, values in data.items():
            if isinstance(values, list) and len(set(values)) != len(values):
                raise ValidationError({field: "不能重复选择"})
        return data


def check_revision(data, row):
    if not isinstance(data, dict) or type(data.get("revision")) is not int:
        raise ValidationError("缺少配置版本，请刷新后重试")
    if data["revision"] != row.revision:
        raise Conflict("运维设置已变化，请刷新后重试", code="ai_changed")


def proposal(data, row):
    check_revision(data, row)
    form = Configuration(data=data, context={"service": Service.load(row.ai)})
    form.is_valid(raise_exception=True)
    return Service(**form.validated_data)


def panel(row):
    service = Service.load(row.ai)
    groups = [{"id": str(pk), "name": name} for pk, name in ResearchGroup.objects.order_by("pk").values_list("pk", "name")]
    options = service.options()
    try:
        options["url"] = ai_gateway.normalize(service.url or service.codex_url or LOCAL)
    except ValueError:
        options["url"] = LOCAL  # Never echo credentials or paths embedded in a legacy URL.
    if not service.managed and row.enabled is None and settings.PHASE_AI_MODE == "off":
        options["web_groups"] = []
    elif not service.managed and service.web_key and not service.web_groups:
        options["web_groups"] = [g["id"] for g in groups]
    return Response({
        "revision": row.revision, "managed": service.managed, "options": options, "local_url": LOCAL,
        "has_web_key": bool(service.web_key), "has_admin_key": bool(service.admin_key),
        "new_web_url": bool(service.web_key and service.url != options["url"]),
        "new_admin_url": bool(service.admin_key and service.codex_url != options["url"]),
        "documents": bool(settings.PHASE_AI_PREVIEW_URL), "groups": groups,
        "enabled": row.enabled, "intervals": INTERVALS,
    })


def site_policy(service):
    def groups(ids):
        return "、".join(f"#{pk}" for pk in ids) or "无"

    fields = {
        "配置来源": "站点" if service.managed else "部署", "统一额度": audit.flag(service.unified),
        "模型": "、".join(service.models), "开放课题组": groups(service.web_groups),
        "手机接续": groups(service.handoff_groups), "联网搜索": audit.flag(service.search),
        "检测模型": service.monitor_model, "检测间隔": f"{service.interval} 分钟" if service.interval else "关闭",
        # One budget copies these from the shared fields: switching must not read as local access removed.
        "本地模型": "、".join(service.codex_models), "本地课题组": groups(service.codex_groups),
    }
    return fields


def group_policy(service, group):
    return {"范围": "自选模型" if group in service.group_models else "跟随站点",
            "可用模型": "、".join(service.allowed_models(group))}


def save(row, service, user):
    old = Service.load(row.ai)
    modified = [label for key, label in (("url", "网关地址"), ("pool", "账号组"),
                                        ("admin_key", "管理凭证"), ("web_key", "调用凭证"))
                if getattr(service, key) != getattr(old, key)]
    before, after = site_policy(old), site_policy(service)
    if modified or before != after:
        audit.record(user, "ai", before=before, after=after, modified=modified)
    row.ai = service.encrypted()
    row.revision += 1
    row.changed_by = user
    row.save(update_fields=["ai", "revision", "changed_by", "changed_at", "next_probe_at"])
    return panel(row)


class OpsAI(APIView):
    permission_classes = [IsSuperuser]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not request.is_secure() and not settings.DEBUG:
            raise PermissionDenied("请通过 HTTPS 管理 AI 服务")

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


class AIServiceView(OpsAI):
    def get(self, request):
        return panel(ai_service.site())

    @transaction.atomic
    def put(self, request):
        row = modules.lock_settings()
        service = proposal(request.data, row)
        groups = {str(pk) for pk in ResearchGroup.objects.values_list("pk", flat=True)}
        if not set(service.web_groups + service.codex_groups) <= groups:
            raise ValidationError("课题组已变化，请刷新后重试")
        if not set(service.handoff_groups) <= set(service.codex_groups):
            raise ValidationError("手机接续需要先为该课题组开放本地 Codex")
        if service.web_groups and not service.unified and not (service.web_key and service.models):
            raise ValidationError("开放网页 AI 需要网页密钥和模型")
        if service.codex_groups and not (service.admin_key and service.codex_models):
            raise ValidationError("请填写网关管理密钥并选择模型")
        old = Service.load(row.ai)
        ai_service.service_changed.send(sender=Service, previous=old, service=service)
        if old.url != service.url or old.web_key != service.web_key:
            AIProbe.objects.all().delete()
        # A changed target or billing credential needs fresh consent, even if the model name is unchanged.
        if (old.url == service.url and old.web_key and old.web_key == service.web_key
                and old.monitor_model in service.models):
            service = replace(service, monitor_model=old.monitor_model, interval=old.interval)
        else:
            row.next_probe_at = None
        return save(row, service, request.user)


class GroupAI(OpsAI):
    module_key = None
    permission_classes = [IsActiveMember, IsSupervisor]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not request.modules.intersection({"ai", "codex"}):
            raise NotFound(code="module_disabled")


class GroupModels(GroupAI):
    def get(self, request):
        service = ai_service.current()
        if not service.unified:
            raise NotFound()
        return Response({"revision": ai_service.site().revision, "models": service.models,
                         "inherit": str(request.user.group_id) not in service.group_models,
                         "selected": service.allowed_models(request.user.group_id)})

    @transaction.atomic
    def put(self, request):
        row = modules.lock_settings()
        check_revision(request.data, row)
        service = ai_service.current()
        group = str(request.user.group_id)
        if not service.unified or not modules.for_user(request.user).intersection({"ai", "codex"}):
            raise NotFound()
        selected = many(ai_checks.QUALIFIED).run_validation(request.data.get("selected"))
        if not selected or len(selected) != len(set(selected)) or not set(selected) <= set(service.models):
            raise ValidationError("请选择已接入的模型")
        inherit = request.data.get("inherit", False)
        if not isinstance(inherit, bool) or (inherit and selected != service.models):
            raise ValidationError("请核对站点可用模型")
        choices = dict(service.group_models)
        if inherit:
            choices.pop(group, None)
        else:
            choices[group] = selected
        if choices != service.group_models:
            updated = replace(service, group_models=choices)
            ai_service.service_changed.send(sender=Service, previous=service, service=updated)
            row.ai["group_models"] = updated.group_models
            row.revision += 1
            row.save(update_fields=["ai", "revision", "changed_at"])
            audit.record(request.user, "models", group=request.user.group, before=group_policy(service, group),
                         after=group_policy(updated, group))
            ai_service.site(lock=True)
        return self.get(request)


class CheckView(OpsAI):
    def post(self, request):
        service = proposal(request.data, ai_service.site())
        if not (service.web_key or service.admin_key):
            raise ValidationError("请至少填写一种密钥")
        if not cache.add("ai-service:check", True, 3):
            raise Throttled(detail="刚刚检查过连接，请稍后重试")
        return Response({"web": ai_checks.catalog(service, admin=False), "admin": ai_checks.catalog(service, admin=True)})


def confirm(data, service):
    model = data.get("model")
    if not service.managed or not service.web_key or model not in service.models:
        raise ValidationError("请先保存检测密钥并选择已开放的模型")
    if data.get("confirm") is not True:
        raise ValidationError("试问会消耗网关额度，请先确认")
    return model


def health_snapshot():
    row = ai_service.site()
    service = ai_service.current()
    now = timezone.now()
    recent = AIProbe.objects.filter(started_at__gte=now - timedelta(days=1)).order_by("started_at", "pk")
    fields = ("started_at", "status", "latency_ms", "model")
    samples = list(recent.filter(scheduled=True, model=service.monitor_model).values(*fields))
    return Response({
        "configured": bool(service.managed and service.web_key and service.models),
        "model": service.monitor_model, "interval": service.interval,
        "revision": row.revision, "as_of": now, "next_at": row.next_probe_at, "samples": samples,
        "late": bool(row.next_probe_at and row.next_probe_at < now - timedelta(minutes=1)),
        "manual": recent.filter(scheduled=False, model__in=service.models).values(*fields).last(),
    })


class GroupHealth(GroupAI):
    def get(self, request):
        return health_snapshot()


class ProbesView(OpsAI):
    def get(self, request):
        return health_snapshot()

    def post(self, request):
        row = ai_service.site()
        check_revision(request.data, row)
        service = Service.load(row.ai)
        model = confirm(request.data, service)
        if not cache.add("ai-service:probe", True, 30):
            raise Throttled(detail="刚刚试问过，请在 30 秒后重试")
        return Response(ai_checks.probe(service, model, scheduled=False))

    @transaction.atomic
    def put(self, request):
        row = modules.lock_settings()
        check_revision(request.data, row)
        service = Service.load(row.ai)
        interval = request.data.get("interval")
        if not service.managed or type(interval) is not int or interval not in (0, *INTERVALS):
            raise ValidationError("请保存 AI 服务配置并选择检测间隔")
        model = confirm(request.data, service) if interval else service.monitor_model
        if interval and not service.interval:
            row.next_probe_at = timezone.now()
        elif not interval:
            row.next_probe_at = None
        elif interval != service.interval or model != service.monitor_model:
            row.next_probe_at = timezone.now() + timedelta(minutes=interval)
        return save(row, replace(service, monitor_model=model, interval=interval), request.user)
