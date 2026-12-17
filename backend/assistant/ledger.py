from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, Throttled, ValidationError

from codex_access import shared
from core import ai_service
from core.exceptions import Conflict

from . import gateway
from .models import Access, Attachment, Conversation, ReusedFile, Turn, Usage


def month_start():
    return timezone.localdate().replace(day=1)


def month_usage(access, month):
    end = (month + timedelta(days=32)).replace(day=1)
    return Usage.objects.filter(access__in=access, created_at__date__gte=month, created_at__date__lt=end)


def summary(access, month):
    rows = month_usage(access, month)
    stats = rows.values("access__member_id").annotate(
        requests=Count("id"), completed=Count("id", filter=Q(state=Usage.State.DONE)),
    )
    if not ai_service.current().unified:
        stats = stats.annotate(
            unmetered=Count("id", filter=Q(input_tokens=None) | Q(output_tokens=None)),
            input_tokens=Sum("input_tokens", default=0), output_tokens=Sum("output_tokens", default=0),
            cached_tokens=Sum("cached_tokens", default=0),
        )
    return {row.pop("access__member_id"): row for row in stats}


def expire_running():
    Usage.objects.filter(state__in=Usage.ACTIVE, created_at__lt=timezone.now() - timedelta(minutes=5)).update(
        state=Usage.State.INTERRUPTED
    )


def draft_since():
    return timezone.now() - timedelta(days=1)


def conversation_since():
    return timezone.now() - timedelta(days=settings.PHASE_AI_HISTORY_DAYS)


def prune(rows, batches=None):
    count = 0
    while batches is None or batches > 0:
        with transaction.atomic():
            ids = list(rows.select_for_update(skip_locked=True).order_by("pk").values_list("id", flat=True)[:50])
            if not ids:
                break
            rows.filter(pk__in=ids).delete()
            count += len(ids)
        if batches is not None:
            batches -= 1
    return count


def cleanup(*, opportunistic=False):
    # A busy site also reclaims space without a scheduler. Limit work in the interactive request.
    if opportunistic and not cache.add("assistant:cleanup", True, 3600):
        return 0, 0
    batches = 1 if opportunistic else None
    drafts = prune(Attachment.objects.filter(turn=None, created_at__lt=draft_since()), batches)
    chats = prune(Conversation.objects.filter(updated_at__lt=conversation_since()), batches)
    return chats, drafts


def models(user):
    service = ai_service.current()
    return service.allowed_models(user.group_id) if service.unified else service.models


def writable(user, budget=None):
    if ai_service.current().unified:
        grants = shared.active(user).select_for_update(of=("self",))
        if budget:
            grants = grants.filter(pk=budget.pk, changed_at=budget.changed_at)
        grant = grants.first()
        if not grant:
            raise PermissionDenied("请先确认本人的 AI 额度")
        # Legacy Access remains the owner of the member's files, history and usage.
        return Access.objects.select_for_update().get_or_create(
            group=user.group, member=user, defaults={"changed_by_id": grant.changed_by_id},
        )[0]
    access = Access.objects.select_for_update().filter(group=user.group, member=user, enabled=True).first()
    if not access:
        raise PermissionDenied("请先让管理员或导师开通 AI")
    return access


@transaction.atomic
def reserve(user, prompt, budget=None):
    access = writable(user, budget)
    if prompt["model"] not in models(user):
        raise ValidationError({"model": "请选择允许使用的模型"})
    running = Usage.objects.filter(state__in=Usage.ACTIVE)
    if Usage.objects.filter(access=access, request_id=prompt["request_id"]).exists():
        raise Conflict("这条消息已经发送，请打开历史对话查看")
    active = list(running.values_list("access_id", flat=True))
    if access.pk in active:
        raise Conflict("已有回答正在生成，请稍后再试")
    if len(active) >= settings.PHASE_AI_PARALLEL:
        raise Throttled(detail="当前生成任务较多，请稍后再试")
    if not budget and access.monthly_requests and Usage.objects.filter(
        access=access, created_at__date__gte=month_start()
    ).count() >= access.monthly_requests:
        raise Throttled(detail="本月网页请求次数已用完")
    ids = prompt["files"]
    allowed = Q(turn=None, created_at__gte=draft_since())
    if "conversation_id" in prompt:
        # Deletion locks the conversation before its attachments, too.
        conversation = get_object_or_404(Conversation.objects.select_for_update(), access=access,
                                         pk=prompt["conversation_id"], updated_at__gte=conversation_since())
        allowed |= Q(turn__conversation=conversation, turn__usage__state__in=[
            Usage.State.FAILED, Usage.State.INTERRUPTED,
        ])
    files = Attachment.objects.select_for_update(of=("self",)).filter(allowed, access=access, pk__in=ids)
    if len(files) != len(ids):
        raise NotFound("附件已使用、已过期或不存在")
    if sum(len(f.text) for f in files) > 80000:
        raise ValidationError({"files": "附件文字合计超过 80000 字，请分开发送"})
    if "conversation_id" in prompt:
        if conversation.turns.values_list("pk", flat=True).last() != prompt.get("last_turn_id"):
            raise Conflict("其他窗口更新了这条对话，请核对新内容后再发送", code="stale_conversation")
        if conversation.turns.count() >= 100:
            raise ValidationError({"conversation_id": "这条对话已有 100 轮，请新建对话"})
        conversation.save(update_fields=["updated_at"])
    else:
        conversation = Conversation.objects.create(access=access, title=" ".join(prompt["question"].split())[:48])
    request = Usage.objects.create(access=access, model=prompt["model"], request_id=prompt["request_id"])
    turn = Turn.objects.create(conversation=conversation, usage=request, question=prompt["question"], effort=prompt["effort"])
    new, reused = [], []
    for file in files:
        pos = ids.index(file.pk)
        if file.turn_id:
            reused.append(ReusedFile(turn=turn, file=file, position=pos))
        else:
            file.turn, file.position = turn, pos
            new.append(file)
    Attachment.objects.bulk_update(new, ["turn", "position"])
    ReusedFile.objects.bulk_create(reused)
    # Finish member-specific reads before the short site-wide check. Failures roll back this turn.
    data = gateway.payload(turn)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(718503, 1)")
    if running.count() > settings.PHASE_AI_PARALLEL:  # includes this reservation
        raise Throttled(detail="当前生成任务较多，请稍后再试")
    return turn, data


@transaction.atomic
def settle(turn, state, usage):
    row = Usage.objects.select_for_update().get(pk=turn.usage_id)
    if row.state not in Usage.ACTIVE:
        return row.state
    if row.state == Usage.State.STOPPING:
        state = Usage.State.INTERRUPTED
        turn.sources = []
    Usage.objects.filter(pk=row.pk).update(state=state, **usage)
    turn.save(update_fields=["answer", "sources"])
    return state
