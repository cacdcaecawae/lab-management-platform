"""Configure only the normal site-level service, never a real provider."""
import secrets
from dataclasses import replace

from core.ai_service import LOCAL, Service, current
from core.models import ModuleSettings


def setup_ai(group, **fields):
    service = Service(url=LOCAL, models=["test/model"], groups=[str(group.pk)], search=False,
                      handoff_groups=[], pool="", web_key="", admin_key=secrets.token_hex())
    ModuleSettings.objects.update_or_create(pk=1, defaults={"ai": replace(service, **fields).encrypted()})


def update_ai(**fields):
    ModuleSettings.objects.filter(pk=1).update(ai=replace(current(), **fields).encrypted())
