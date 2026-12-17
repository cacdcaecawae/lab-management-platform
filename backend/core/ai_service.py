"""One immutable gateway snapshot per request, including the credential used by a streaming response."""
from base64 import urlsafe_b64encode
from contextvars import ContextVar
from dataclasses import dataclass, field

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.dispatch import Signal
from django.utils.crypto import salted_hmac

from .models import ModuleSettings

LOCAL = "http://magpie:3425/v1"
service_changed = Signal()
_scope = ContextVar("ai_service", default=None)


def middleware(get_response):
    def handle(request):
        token = _scope.set({})
        try:
            return get_response(request)
        finally:
            _scope.reset(token)
    return handle


def site(*, lock=False):
    # The module selection and gateway must come from the same read, including after taking the issuance lock.
    cache = _scope.get()
    if lock:
        row = ModuleSettings.objects.select_for_update().get_or_create(pk=1)[0]
    elif cache:
        return cache["row"]
    else:
        row = ModuleSettings.objects.filter(pk=1).first() or ModuleSettings()
    if cache is not None:
        cache.clear()
        cache["row"] = row
    return row


def current():
    cache = _scope.get()
    if cache and "service" in cache:
        return cache["service"]
    service = Service.load(site().ai)
    if cache is not None:
        cache["service"] = service
    return service


def cipher(url, purpose):
    key = salted_hmac("phase.ai.v1", f"{purpose}:{url}", algorithm="sha256").digest()
    return Fernet(urlsafe_b64encode(key))


@dataclass(frozen=True)
class Service:
    url: str
    models: list
    web_groups: list
    search: bool
    codex_models: list
    codex_groups: list
    handoff_groups: list
    pool: str
    web_key: str = field(repr=False)
    admin_key: str = field(repr=False)
    monitor_model: str = ""
    interval: int = 0
    managed: bool = True
    unified: bool = False
    group_models: dict = field(default_factory=dict)

    def allowed_models(self, group_id):
        if not self.unified:
            return self.codex_models
        allowed = self.group_models.get(str(group_id), self.models)
        return [m for m in allowed if m in self.models]

    @property
    def codex_url(self):
        return self.url if self.managed else settings.PHASE_CODEX_GATEWAY

    @classmethod
    def load(cls, data):
        if data is None:
            return cls(
                url=settings.PHASE_AI_BASE_URL, models=settings.PHASE_AI_MODELS, web_groups=settings.PHASE_AI_GROUPS,
                search=settings.PHASE_AI_SEARCH, codex_models=settings.PHASE_CODEX_MODELS,
                codex_groups=settings.PHASE_CODEX_GROUPS, handoff_groups=settings.PHASE_CODEX_HANDOFF_GROUPS,
                pool=settings.PHASE_CODEX_POOL, web_key=settings.PHASE_AI_API_KEY,
                admin_key=settings.PHASE_CODEX_ADMIN_KEY, managed=False,
            )
        values = data.copy()
        for key in ("web_key", "admin_key"):
            if values[key]:
                try:
                    values[key] = cipher(data["url"], key).decrypt(values[key]).decode()
                except InvalidToken:  # A site key change must not fall back to a different deployment's credentials.
                    values[key] = ""
        return cls(**values)

    def options(self):
        return {
            "url": self.url, "models": self.models, "web_groups": self.web_groups, "search": self.search,
            "codex_models": self.codex_models, "codex_groups": self.codex_groups, "handoff_groups": self.handoff_groups,
            "pool": self.pool, "monitor_model": self.monitor_model, "interval": self.interval, "unified": self.unified,
        }

    def encrypted(self):
        values = self.options()
        if self.unified:
            values["group_models"] = self.group_models
        else:
            values.pop("unified")
        for key in ("web_key", "admin_key"):
            plain = getattr(self, key)
            values[key] = cipher(self.url, key).encrypt(plain.encode()).decode() if plain else ""
        return values
