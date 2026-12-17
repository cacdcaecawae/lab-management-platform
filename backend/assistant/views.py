import json
import time
from dataclasses import replace
from datetime import datetime

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.functions import ExtractDay
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from codex_access import shared
from core import ai_service, audit
from core.exceptions import Conflict
from core.files import FileTooLarge, download
from core.modules import web_configured
from core.permissions import IsActiveMember, IsSupervisor

from . import documents, gateway, ledger
from .models import Access, Attachment, Conversation, Turn, Usage
from .serializers import AccessUpdate, ConversationInfo, FileInfo, Prompt, TurnInfo


def own(user):
    return Access.objects.filter(member=user, group=user.group)


def conversations(user):
    return Conversation.objects.filter(access__in=own(user), updated_at__gte=ledger.conversation_since())


def attachments(user):
    return Attachment.objects.filter(access__in=own(user)).filter(
        Q(turn=None, created_at__gte=ledger.draft_since()) | Q(turn__conversation__updated_at__gte=ledger.conversation_since())
    )


class PrivateView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


def allowance(access):
    return {"enabled": bool(access and access.enabled), "monthly_requests": access.monthly_requests if access else 0}


class Overview(PrivateView):
    def get(self, request):
        access = own(request.user)
        totals = ledger.summary(access, ledger.month_start())
        service = ai_service.current()
        rights = ({"enabled": shared.active(request.user).exists(), "monthly_requests": 0}
                  if service.unified else allowance(access.first()))
        return Response({
            **rights, "configured": web_configured(), "unified": service.unified,
            "models": ledger.models(request.user), "search": service.search,
            "documents": bool(settings.PHASE_AI_PREVIEW_URL), "history_days": settings.PHASE_AI_HISTORY_DAYS,
            "usage": totals.get(request.user.pk), "drafts": FileInfo(
                attachments(request.user).filter(turn=None).order_by("-pk"), many=True
            ).data,
        })


class GroupUsage(PrivateView):
    permission_classes = [IsActiveMember, IsSupervisor]

    def get(self, request):
        month = ledger.month_start()
        if "month" in request.query_params:
            try:
                month = datetime.strptime(request.query_params["month"], "%Y-%m").date()
                if not 2000 <= month.year <= 2100:
                    raise ValueError
            except ValueError:
                raise ValidationError({"month": "月份格式应为 YYYY-MM"}) from None
        group = request.user.group
        grants = Access.objects.filter(group=group)
        totals = ledger.summary(grants, month)
        unified = ai_service.current().unified
        by_member = {} if unified else {g.member_id: g for g in grants}
        rows = []
        for user in group.members.filter(pending=False).order_by("name", "pk"):
            rights = {} if unified else allowance(by_member.get(user.pk))
            rows.append({"id": user.pk, "name": user.display_name, "active": user.is_active,
                         **rights, "usage": totals.pop(user.pk, None)})
        # A transfer must not expose the new group's identity or grant management over its members.
        for usage in totals.values():
            rows.append({"id": None, "name": "已离组成员", "active": False, **allowance(None), "usage": usage})
        daily = ledger.month_usage(grants, month).values(day=ExtractDay("created_at")).annotate(requests=Count("pk"))
        return Response({"month": month.strftime("%Y-%m"), "members": rows, "daily": list(daily.order_by("day"))})


def web_access(access):
    return {"启用": audit.flag(access and access.enabled), "每月次数": (access.monthly_requests or "不限") if access else None}


class Grant(PrivateView):
    permission_classes = [IsActiveMember, IsSupervisor]

    @transaction.atomic
    def patch(self, request, pk):
        if ai_service.current().unified:
            raise Conflict("本站已改用统一额度，请在成员密钥中设置")
        user = get_object_or_404(User.objects.select_for_update(), group=request.user.group, pending=False, pk=pk)
        form = AccessUpdate(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        if not form.validated_data or (form.validated_data.get("enabled") and not user.is_active):
            raise ValidationError("请确认成员在籍并选择要修改的授权")
        before = web_access(Access.objects.filter(member=user, group=user.group).first())
        access, _ = Access.objects.update_or_create(
            member=user, group=user.group, defaults={**form.validated_data, "changed_by": request.user}
        )
        if before != web_access(access):
            audit.record(request.user, "web", target=user, before=before, after=web_access(access))
        return Response(allowance(access))


class History(PrivateView, ListAPIView):
    serializer_class = ConversationInfo

    def get_queryset(self):
        return conversations(self.request.user)


class ConversationDetail(PrivateView):
    def get(self, request, pk):
        obj = get_object_or_404(conversations(request.user), pk=pk)
        ledger.expire_running()
        turns = obj.turns.select_related("usage").prefetch_related("files", "reused__file")
        return Response({**ConversationInfo(obj).data, "turns": TurnInfo(turns, many=True).data})

    @transaction.atomic
    def delete(self, request, pk):
        ledger.expire_running()
        obj = get_object_or_404(conversations(request.user).select_for_update(), pk=pk)
        if obj.turns.filter(usage__state__in=Usage.ACTIVE).exists():
            raise Conflict("回答正在生成，请稍后再删除")
        obj.delete()
        return Response(status=204)


def line(**event):
    return (json.dumps(event, ensure_ascii=False) + "\n").encode()


def stream(turn, data, service):
    state, usage, error = Usage.State.INTERRUPTED, {}, "生成已中断"
    try:
        yield line(conversation=ConversationInfo(turn.conversation).data, turn=TurnInfo(turn).data)
        running = Usage.objects.filter(pk=turn.usage_id, state=Usage.State.RUNNING)
        next_check = time.monotonic() + 0.5
        events = gateway.generate(data, service) if running.exists() else ()
        for event in events:
            if "delta" in event:
                if time.monotonic() >= next_check:
                    if not running.exists():
                        break
                    next_check = time.monotonic() + 0.5
                if len(turn.answer) + len(event["delta"]) > 100000:
                    error = "回答太长，已暂停"
                    break
                turn.answer += event["delta"]
                yield line(delta=event["delta"])
                continue
            usage = event.get("usage", {})
            if event.get("error") or not turn.answer:
                state = Usage.State.INTERRUPTED if turn.answer else Usage.State.FAILED
                error = event.get("error", "模型没有返回文字")
            else:
                state, error, turn.sources = Usage.State.DONE, "", event["sources"]
            break
    finally:
        final = ledger.settle(turn, state, usage)
        if final != state:
            state, error = final, "生成已中断"
    yield line(state=state, error=error, sources=turn.sources)


class Stop(PrivateView):
    def post(self, request, pk):
        turn = get_object_or_404(Turn.objects.filter(conversation__in=conversations(request.user)), pk=pk)
        updated = Usage.objects.filter(pk=turn.usage_id, state=Usage.State.RUNNING).update(state=Usage.State.STOPPING)
        return Response({"stopped": bool(updated) or turn.usage.state == Usage.State.STOPPING})


class GatewayUnavailable(APIException):
    status_code = 503
    default_detail = "尚未配置模型服务"
    default_code = "ai_unavailable"


class Send(PrivateView):
    def post(self, request):
        if not web_configured():
            raise GatewayUnavailable()
        prompt = Prompt(data=request.data)
        prompt.is_valid(raise_exception=True)
        ledger.cleanup(opportunistic=True)
        ledger.expire_running()
        service = ai_service.current()
        budget = None
        if service.unified:
            if prompt.validated_data["model"] not in ledger.models(request.user):
                raise ValidationError({"model": "请选择允许使用的模型"})
            budget, key = shared.for_web(request.user)
            service = replace(service, web_key=key)
        turn, data = ledger.reserve(request.user, prompt.validated_data, budget)
        response = StreamingHttpResponse(stream(turn, data, service),
                                         content_type="application/x-ndjson; charset=utf-8")
        response["X-Accel-Buffering"] = "no"
        return response


class Upload(PrivateView):
    def initial(self, request, *args, **kwargs):
        # Session authentication can parse multipart data when checking CSRF.
        if int(request.META.get("CONTENT_LENGTH") or 0) > 9 * documents.MB:
            raise FileTooLarge("单个附件不能超过 8 MB")
        super().initial(request, *args, **kwargs)

    def post(self, request):
        with transaction.atomic():
            grant = ledger.writable(request.user)
        ledger.cleanup(opportunistic=True)
        return Response(FileInfo(documents.upload(request, grant)).data, status=201)


class FileDetail(PrivateView):
    def get(self, request, pk, page=None):
        file = get_object_or_404(attachments(request.user), pk=pk)
        if page is not None:
            return documents.page_image(file, page)
        if request.query_params.get("text") == "1":
            return Response({"text": file.text})
        return download(file.original, file.name, as_attachment=request.query_params.get("download") == "1")

    @transaction.atomic
    def delete(self, request, pk):
        file = get_object_or_404(Attachment.objects.select_for_update(), access__in=own(request.user), pk=pk, turn=None)
        file.delete()
        return Response(status=204)


class ExportWord(PrivateView):
    def get(self, request, pk):
        turn = get_object_or_404(Turn.objects.select_related("conversation"), conversation__in=conversations(request.user), pk=pk)
        return documents.word_file(turn)
