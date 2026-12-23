"""模型核验: ask one gateway account three number questions, let ModelTrace say which model answered.

Accounts are kept by the gateway's opaque id. Names, prompts, answers and upstream errors are not stored.
"""
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from threading import Thread

from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from core import ai_gateway, ai_service, modules
from core.exceptions import Conflict

from . import ai_checks
from .ai import OpsAI, check_revision
from .models import ModelCheck

ASK_SECONDS = 150
STALE = timedelta(minutes=6)  # longer than three parallel answers and the analysis; the process running it is gone
FIELDS = ("id", "account", "model", "started_at", "status", "answered", "error", "verdict", "top")


def trace(job=None):
    with ai_gateway.exchange(settings.MODELTRACE_URL + "/", json.dumps(job).encode() if job else None,
                             "application/json", seconds=95 if job else 3) as response:
        if response.status != 200:
            raise ValueError
        return json.loads(response.read(1024**2))


def library():
    try:
        info = trace()
        return {"date": info["date"], "models": [m for m in info["models"] if isinstance(m, str)]}
    except (OSError, ValueError, KeyError, TypeError, ai_gateway.Unavailable):
        return None


def accounts(service, known):
    """The gateway's signed-in accounts, also those switched off, with the models both sides know. None: no answer."""
    found = []

    def parse(response):
        for item in json.loads(response.read(1024**2))["data"]:
            if item["kind"] != "account":
                continue
            prefix = item["provider"] + "/"
            models = [m for m in service.models if m.startswith(prefix) and m.removeprefix(prefix) in known]
            if models and len(item["pin"]) <= 200 and item["pin"].isascii():
                found.append({"id": item["pin"], "name": str(item["user"])[:200], "on": item["on"] is True, "models": models})
        return "ok"

    try:
        result = ai_checks.check(service.url + "/magpie/accounts", service.admin_key, parse)
    except (KeyError, TypeError, AttributeError):
        return None
    return found if result["status"] == "ok" else None


def ask(service, account, model, challenge):
    text = []

    def parse(response):
        for event in ai_gateway.events(response):
            kind = event.get("type")
            if kind == "response.output_text.delta" and isinstance(event.get("delta"), str):
                text.append(event["delta"])
            elif kind == "response.completed":
                return "ok" if text else "no_text"
            elif kind in ("error", "response.failed", "response.incomplete"):
                return "flagged" if "usage policy" in json.dumps(event) else "incomplete"
        return "incomplete"

    data = json.dumps({
        "model": model, "stream": True, "store": False, "max_output_tokens": 8000, "reasoning": {"effort": "medium"},
        "input": [{"role": "user", "content": [{"type": "input_text", "text": challenge["prompt"]}]}],
    }).encode()
    status = ai_checks.check(service.url + "/responses", service.web_key, parse, data, seconds=ASK_SECONDS, account=account)["status"]
    return status, {"text": "".join(text)[:20000], "expected_count": challenge["expected_count"]}


def run(check, service):
    try:
        challenges = trace({"do": "challenges"})["challenges"]
        if len(challenges) != 3 or any(not isinstance(c["prompt"], str) or len(c["prompt"]) > 2000 for c in challenges):
            raise ValueError
        answers, failures = [], []
        with ThreadPoolExecutor(3) as pool:
            for task in as_completed([pool.submit(ask, service, check.account, check.model, c) for c in challenges]):
                status, answer = task.result()
                if status == "ok":
                    answers.append(answer)
                    ModelCheck.objects.filter(pk=check.pk).update(answered=len(answers))
                else:
                    failures.append(status)
        if len(answers) < 2:
            result = {"status": "failed", "error": failures[0]}
        else:
            found = trace({"do": "analyze", "answers": answers})
            model = check.model.partition("/")[2]
            sure = found["used"] >= 2 and found["accepted"]
            result = {"status": "done", "top": found["top"],
                      "verdict": "unsure" if not sure else "same" if found["accepted"] == model else "diff"}
    except Exception:  # Whatever broke, the row must not stay running. Upstream text is never logged.
        result = {"status": "failed", "error": "trace"}
    try:
        ModelCheck.objects.filter(pk=check.pk).update(**result)
    finally:
        close_old_connections()


def start(check, service):
    # shortcut: a restart of the site loses a running check (shown as interrupted), queue it in monitor_ai if that hurts
    Thread(target=run, args=(check, service), daemon=True).start()


def rows():
    """The last five of each account and model."""
    seen, result, now = {}, [], timezone.now()
    for row in ModelCheck.objects.order_by("-pk").values(*FIELDS)[:500]:
        key = row["account"], row["model"]
        seen[key] = seen.get(key, 0) + 1
        if seen[key] <= 5:
            if row["status"] == "running" and row["started_at"] < now - STALE:
                row.update(status="failed", error="interrupted")
            result.append(row)
    return result


class ModelChecksView(OpsAI):
    def get(self, request):
        row = ai_service.site()
        service = ai_service.current()
        if not settings.MODELTRACE_URL or not (service.web_key and service.admin_key):
            return Response({"configured": False})
        if "checks" in request.query_params:  # polled while one runs: neither the gateway nor ModelTrace is asked
            return Response({"checks": rows()})
        found = library()
        return Response({
            "configured": True, "revision": row.revision, "library": found and found["date"],
            "accounts": accounts(service, found["models"]) if found else [], "checks": rows(),
        })

    def post(self, request):
        row = ai_service.site()
        check_revision(request.data, row)
        service = ai_service.current()
        if request.data.get("confirm") is not True:
            raise ValidationError("核验会消耗账号额度，请先确认")
        account, model = request.data.get("account"), request.data.get("model")
        found = library() if settings.MODELTRACE_URL and service.web_key and service.admin_key else None
        choices = accounts(service, found["models"]) if found else None
        if not any(a["id"] == account and model in a["models"] for a in choices or []):
            raise ValidationError("账号或模型已变化，请刷新后重试")
        with transaction.atomic():
            check_revision(request.data, modules.lock_settings())  # may have changed while the gateway was asked
            if ModelCheck.objects.filter(status="running", started_at__gte=timezone.now() - STALE).exists():
                raise Conflict("另一个账号正在核验，请稍后再试", code="model_check_running")
            check = ModelCheck.objects.create(account=account, model=model)
        start(check, service)
        return Response({"checks": rows()}, status=201)
