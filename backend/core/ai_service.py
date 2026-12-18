"""One immutable gateway snapshot per request, including the credential used by a streaming response."""
from base64 import urlsafe_b64encode
from contextvars import ContextVar
from dataclasses import dataclass, field

from cryptography.fernet import Fernet, InvalidToken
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
    groups: list
    search: bool
    handoff_groups: list
    pool: str
    web_key: str = field(repr=False)
    admin_key: str = field(repr=False)
    monitor_model: str = ""
    interval: int = 0
    managed: bool = True

    @classmethod
    def load(cls, data):
        if not data or "groups" not in data:
            return cls(url=LOCAL, models=[], groups=[], handoff_groups=[], search=False, pool="",
                       web_key="", admin_key="", managed=False)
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
            "url": self.url, "models": self.models, "groups": self.groups, "search": self.search,
            "handoff_groups": self.handoff_groups, "pool": self.pool,
            "monitor_model": self.monitor_model, "interval": self.interval,
        }

    def encrypted(self):
        values = self.options()
        for key in ("web_key", "admin_key"):
            plain = getattr(self, key)
            values[key] = cipher(self.url, key).encrypt(plain.encode()).decode() if plain else ""
        return values
