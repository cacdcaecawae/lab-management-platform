"""No prompts, model output, account identities or upstream errors are retained."""
import json
import re
import ssl
import time
from datetime import timedelta
from http.client import HTTPException

from django.db import transaction
from django.utils import timezone

from core import ai_gateway as gateway
from core.ai_service import Service
from core.models import ModuleSettings

from .models import AIProbe

MODEL = r"[\w.-]+(?:/[\w.+:/-]+)?"


def check(url, key, parse, data=None, *, seconds=None, account=None):
    start = time.perf_counter()
    seconds = seconds or (30 if data else 5)
    pin = {"account": account} if account else {}
    try:
        try:
            with gateway.exchange(url, data, "application/json", key, True, seconds, **pin) as response:
                if response.status == 200:
                    status = parse(response)
                else:
                    status = {401: "unauthorized", 403: "unauthorized", 404: "not_found", 429: "limited"}.get(
                        response.status, "upstream" if response.status >= 500 else "rejected")
        except gateway.NotSent as exc:
            raise exc.__cause__ or exc  # the failed connection itself says what to fix (certificate, timeout...)
    except ssl.SSLCertVerificationError:
        status = "certificate"
    except TimeoutError:
        status = "timeout"
    except OSError:
        status = "unreachable"
    except (HTTPException, ValueError, RecursionError, gateway.Unavailable):
        status = "invalid"
    elapsed = time.perf_counter() - start
    return {"status": "timeout" if elapsed >= seconds else status, "latency_ms": max(1, round(elapsed * 1000))}


def catalog(service, *, admin):
    result = {"models": [], "pools": []}
    key = service.admin_key if admin else service.web_key
    if not key:
        return {**result, "status": "unset", "latency_ms": None}

    def parse(response):
        payload = json.loads(response.read(4 * 1024**2))
        items = payload.get("models" if admin else "data") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return "invalid"
        pattern = gateway.MODEL_ID if admin else MODEL
        result["models"] = list(dict.fromkeys(
            item["id"] for item in items if isinstance(item, dict) and isinstance(item.get("id"), str)
            and len(item["id"]) <= 128 and re.fullmatch(pattern, item["id"])
        ))
        if admin:
            groups = payload.get("groups")
            if isinstance(groups, list):
                result["pools"] = [
                    {"id": g["id"], "name": g["name"]} for g in groups if isinstance(g, dict)
                    and all(isinstance(g.get(k), str) and 0 < len(g[k]) <= 128 and g[k].isprintable()
                            for k in ("name", "id"))
                ][:500]
            if service.pool:
                try:
                    _, providers = gateway.account_group(groups, service.pool)
                except gateway.Unavailable:
                    result["models"] = []
                    return "pool"
                if any(m.partition("/")[0].lower() not in providers for m in result["models"]):
                    result["models"] = []
                    return "pool"
        return "ok" if result["models"] else "empty"

    path = gateway.ADMIN_PATH if admin else ""
    result.update(check(service.url + path + "/models", key, parse))
    return result


def completion(response):
    text = False
    for event in gateway.events(response):
        kind = event.get("type")
        if kind == "response.output_text.delta":
            text |= isinstance(event.get("delta"), str) and bool(event["delta"].strip())
        elif kind == "response.completed":
            final = event.get("response")
            if not isinstance(final, dict) or final.get("error") or final.get("status", "completed") != "completed":
                return "incomplete"
            return "ok" if text else "no_text"
        elif kind in ("error", "response.failed", "response.incomplete"):
            return "incomplete"
    return "incomplete"


def probe(service, model, *, scheduled):
    started = timezone.now()
    data = json.dumps({
        "model": model, "stream": True, "store": False, "max_output_tokens": 128,
        "input": [{"role": "user", "content": [{"type": "input_text", "text": "Reply only with OK."}]}],
    }).encode()
    result = check(service.url + "/responses", service.web_key, completion, data)
    with transaction.atomic():
        row = ModuleSettings.objects.select_for_update().get(pk=1)
        active = Service.load(row.ai)
        if service.url == active.url and service.web_key == active.web_key and model in active.models:
            AIProbe.objects.filter(started_at__lt=started - timedelta(days=1)).delete()
            AIProbe.objects.create(started_at=started, model=model, scheduled=scheduled, **result)
    return {"model": model, "started_at": started, "scheduled": scheduled, **result}


def run_due():
    now = timezone.now()
    with transaction.atomic():
        row = ModuleSettings.objects.select_for_update().filter(pk=1, next_probe_at__lte=now).first()
        if not row:
            return
        service = Service.load(row.ai)
        if not (service.managed and service.interval and service.web_key and service.monitor_model in service.models):
            return
        # Claim before I/O. A crash can skip one sample, never bill twice or catch up missed slots.
        ModuleSettings.objects.filter(pk=1).update(next_probe_at=now + timedelta(minutes=service.interval))
    probe(service, service.monitor_model, scheduled=True)
