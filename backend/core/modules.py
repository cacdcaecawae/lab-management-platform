"""Site-wide module selection, further restricted by each group's AI configuration."""
import re

from django.conf import settings

from . import ai_service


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
    service = ai_service.current()
    if service.unified:
        return codex_configured()
    return bool(service.url and service.web_key and service.models)


def codex_configured():
    service = ai_service.current()
    return bool(service.codex_url and service.admin_key and service.codex_models
                and all(re.fullmatch(r"[\w.-]+/[\w.-]+", m) for m in service.codex_models)
                and not service.pool.startswith(("!", "@")))


def defaults():
    # The old deployment modes changed navigation only. Do not close existing APIs on upgrade.
    selected = BUSINESS.copy()
    service = ai_service.current()
    web = bool(service.web_groups) if service.managed else settings.PHASE_AI_MODE in {"ai", "ai-reports", "full"}
    if web:
        selected.add("ai")
    if service.codex_groups:
        selected.add("codex")
        if service.handoff_groups:
            selected.add("handoff")
    return selected


def selection():
    # One small read per business request. A process-local cache would let another worker accept stale keys.
    return ai_service.site().enabled


def business_selection():
    # Only AI has group restrictions. Batch reminders need no gateway snapshot per notification.
    selected = selection()
    return BUSINESS if selected is None else BUSINESS.intersection(selected)


def lock_settings():
    # Both ops changes and short-lived credential issuance take this lock before any grant locks.
    return ai_service.site(lock=True)


def for_group(group_id, selected):
    if not group_id:
        return set()
    group = str(group_id)
    keys = defaults() if selected is None else set(selected)
    service = ai_service.current()
    if (service.managed or service.web_groups) and group not in service.web_groups:
        keys.discard("ai")
    if group not in service.codex_groups:
        keys.discard("codex")
    if "codex" not in keys or group not in service.handoff_groups:
        keys.discard("handoff")
    return keys


def for_user(user):
    return for_group(user.group_id, selection()) if user.group_id else set()
