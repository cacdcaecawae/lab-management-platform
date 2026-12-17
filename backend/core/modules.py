"""Site-wide module selection, further restricted by each group's AI configuration."""
import re

from django.conf import settings

from .models import ModuleSettings


# Stable API names. The panel and validation use the same list.
MODULES = {
    "ai": "网页 AI",
    "codex": "本地 Codex",
    "handoff": "手机接续",
    "reports": "周报",
    "meetings": "组会",
    "projects": "项目与任务",
    "research": "科研记录与数据",
    "equipment": "设备与预约",
    "specimens": "试件管理",
    "inventory": "耗材库存",
    "procurement": "采购与报销",
    "knowledge": "知识库",
    "achievements": "成果归档",
    "workbench": "工作台",
    "notifications": "通知",
    "members": "成员管理",
}
AI = {"ai", "codex", "handoff"}
BUSINESS = MODULES.keys() - AI

# The remaining apps have the same key as their Django app.
APP_KEYS = {
    "accounts": "members", "datasets": "research", "assistant": "ai",
    "core": "notifications", "codex_access": "codex",
}
PAGE_KEYS = {
    "experiments": "research", "runs": "research", "datasets": "research",
    "bookings": "equipment", "consumables": "inventory", "purchases": "procurement",
    "reimbursements": "procurement", "funds": "procurement",
}


def model_key(model):
    app = model._meta.app_label
    return APP_KEYS.get(app, app)


def web_configured():
    return bool(settings.PHASE_AI_BASE_URL and settings.PHASE_AI_API_KEY and settings.PHASE_AI_MODELS)


def codex_configured():
    return bool(settings.PHASE_CODEX_GATEWAY and settings.PHASE_CODEX_ADMIN_KEY and settings.PHASE_CODEX_MODELS
                and all(re.fullmatch(r"[\w.-]+/[\w.-]+", m) for m in settings.PHASE_CODEX_MODELS)
                and not settings.PHASE_CODEX_POOL.startswith(("!", "@")))


def defaults():
    # The old deployment modes changed navigation only. Do not close existing APIs on upgrade.
    selected = BUSINESS.copy()
    if settings.PHASE_AI_MODE in {"ai", "ai-reports", "full"}:
        selected.add("ai")
    if settings.PHASE_CODEX_GROUPS:
        selected.add("codex")
        if settings.PHASE_CODEX_HANDOFF_GROUPS:
            selected.add("handoff")
    return selected


def selection():
    # One small read per business request. A process-local cache would let another worker accept stale keys.
    return ModuleSettings.objects.filter(pk=1).values_list("enabled", flat=True).first()


def lock_settings():
    # Both ops changes and short-lived credential issuance take this lock before any grant locks.
    return ModuleSettings.objects.select_for_update().get_or_create(pk=1)[0]


def for_group(group_id, selected):
    if not group_id:
        return set()
    group = str(group_id)
    keys = defaults() if selected is None else set(selected)
    if settings.PHASE_AI_GROUPS and group not in settings.PHASE_AI_GROUPS:
        keys.discard("ai")
    if group not in settings.PHASE_CODEX_GROUPS:
        keys.discard("codex")
    if "codex" not in keys or group not in settings.PHASE_CODEX_HANDOFF_GROUPS:
        keys.discard("handoff")
    return keys


def for_user(user):
    return for_group(user.group_id, selection()) if user.group_id else set()
