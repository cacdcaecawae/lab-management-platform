"""Log only the fields selected at each management action. No requests, model dumps or exception text."""
from datetime import timedelta

from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import AdminEvent

ACTIONS = {
    "disable_two_factor": "关闭二次验证",
    "first_use": "核对 AI 首次开通",
    "reset_budget": "重置本期 AI 额度",
    "budget": "AI 额度", "recover": "重建 AI 授权", "web": "网页 AI 权限", "models": "本组模型",
    "account": "账号与权限", "create": "新建账号", "password": "重置密码", "approve": "注册通过",
    "reject": "注册拒绝", "signup": "注册链接", "group": "课题组设置", "modules": "功能管理",
    "ai": "AI 服务", "mail": "邮件设置", "notice": "公告", "skill": "组内 skill",
}
OUTCOMES = {"applied": "已生效", "pending": "待同步", "conflict": "冲突未修改", "failed": "失败"}


def cutoff():
    return timezone.now() - timedelta(days=730)


def flag(value):
    return "开启" if value else "关闭"


def record(actor, action, *, group=None, target=None, before=None, after=None, modified=(),
           outcome="applied", batch=None):
    if target is not None:
        group = actor.group if target.group_id == actor.group_id else target.group
    group_id = group.pk if group else None
    # The client can only link rows from the same actor, group and action.
    batch_id = salted_hmac("phase.audit", f"{actor.pk}:{group_id}:{action}:{batch}").hexdigest()[:24] if batch else ""
    before, after = before or {}, after or {}
    changes = [{"field": k, "old": before.get(k), "new": after.get(k)}
               for k in dict.fromkeys([*before, *after]) if before.get(k) != after.get(k)]
    changes.extend({"field": k, "old": None, "new": "已修改"} for k in modified)
    return AdminEvent.objects.create(
        actor_id=actor.pk, actor=actor.name or ("运维" if actor.is_superuser else "成员"),
        group_id=group_id, group=group.name if group else "", target_id=target.pk if target else None,
        target=target.name if target and action != "reject" else "", action=action, outcome=outcome,
        batch=batch_id, changes=changes,
    )
