import json
import time
from datetime import datetime

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from core.exceptions import Conflict
from core.files import FileTooLarge, download
from core.permissions import IsActiveMember, IsAdvisor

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


def configured():
    return bool(settings.PHASE_AI_BASE_URL and settings.PHASE_AI_API_KEY and settings.PHASE_AI_MODELS)


class PrivateView(APIView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.user.ai_mode == "off":
            raise NotFound()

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
        return Response({
            **allowance(access.first()), "configured": configured(),
            "models": settings.PHASE_AI_MODELS, "search": settings.PHASE_AI_SEARCH,
            "documents": bool(settings.PHASE_AI_PREVIEW_URL), "history_days": settings.PHASE_AI_HISTORY_DAYS,
            "usage": totals.get(request.user.pk), "drafts": FileInfo(
                attachments(request.user).filter(turn=None).order_by("-pk"), many=True
            ).data,
        })


class GroupUsage(PrivateView):
    permission_classes = [IsActiveMember, IsAdvisor]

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
        by_member = {g.member_id: g for g in grants}
        rows = []
        for user in group.members.filter(pending=False).order_by("name", "pk"):
            rows.append({"id": user.pk, "name": user.display_name, "active": user.is_active,
                         **allowance(by_member.get(user.pk)), "usage": totals.pop(user.pk, None)})
        # A transfer must not expose the new group's identity or grant management over its members.
        for usage in totals.values():
            rows.append({"id": None, "name": "已离组成员", "active": False, **allowance(None), "usage": usage})
        return Response({"month": month.strftime("%Y-%m"), "members": rows})


class Grant(PrivateView):
    permission_classes = [IsActiveMember, IsAdvisor]

    @transaction.atomic
    def patch(self, request, pk):
        user = get_object_or_404(User.objects.select_for_update(), group=request.user.group, pending=False, pk=pk)
        form = AccessUpdate(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        if not form.validated_data or (form.validated_data.get("enabled") and not user.is_active):
            raise ValidationError("请确认成员在籍并选择要修改的授权")
        access, _ = Access.objects.update_or_create(
            member=user, group=user.group, defaults={**form.validated_data, "changed_by": request.user}
        )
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


def stream(turn, data):
    state, usage, error = Usage.State.INTERRUPTED, {}, "生成已中断"
    try:
        yield line(conversation=ConversationInfo(turn.conversation).data, turn=TurnInfo(turn).data)
        running = Usage.objects.filter(pk=turn.usage_id, state=Usage.State.RUNNING)
        next_check = time.monotonic() + 0.5
        events = gateway.generate(data) if running.exists() else ()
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
        if not configured():
            raise GatewayUnavailable()
        prompt = Prompt(data=request.data)
        prompt.is_valid(raise_exception=True)
        ledger.cleanup(opportunistic=True)
        ledger.expire_running()
        turn, data = ledger.reserve(request.user, prompt.validated_data)
        response = StreamingHttpResponse(stream(turn, data), content_type="application/x-ndjson; charset=utf-8")
        response["X-Accel-Buffering"] = "no"
        return response


class Upload(PrivateView):
    def initial(self, request, *args, **kwargs):
        # Session authentication can parse multipart data when checking CSRF.
        if int(request.META.get("CONTENT_LENGTH") or 0) > 9 * documents.MB:
            raise FileTooLarge("单个附件不能超过 8 MB")
        super().initial(request, *args, **kwargs)

    def post(self, request):
        grant = own(request.user).filter(enabled=True).first()
        if not grant:
            raise PermissionDenied("请先让导师开通 AI")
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
