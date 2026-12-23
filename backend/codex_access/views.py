import hashlib
import json
import re
import secrets
import uuid
from contextlib import ExitStack
from http.client import HTTPException
from io import BytesIO
from threading import BoundedSemaphore

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.http import FileResponse, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, Throttled, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from core import ai_gateway, ai_service, audit, modules
from core.exceptions import Conflict
from core.permissions import IsActiveMember, IsSupervisor

from . import magpie, shared, usage
from .models import CodexGrant
from .dashboard import overview as group_usage

MAX_HELPER = 4 * 1024 * 1024
MAX_RELAY_BODY = 32 * 1024 * 1024  # Same as nginx.codex.inc and responses.py.
RELAY_SLOTS = BoundedSemaphore(4)  # Keep half of each Gunicorn worker's eight threads for the site.


def windows_available():
    path = settings.PHASE_CODEX_HELPER
    try:
        return path.is_file() and 0 < path.stat().st_size <= MAX_HELPER
    except OSError:
        return False


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def authorized(authorization):
    token = re.fullmatch(r"Bearer ([!-~]{32,192})", authorization, re.I)
    if not token or not magpie.configured():
        return None
    grant = CodexGrant.objects.select_related("member").filter(
        digest=digest(token[1]), policy=magpie.policy(), quota_amount__gt=0, sync_pending=False,
        pending_amount__isnull=True,
        group_id=F("member__group_id"), member__is_active=True, member__must_change_password=False,
    ).first()
    if not grant or "codex" not in modules.for_user(grant.member):
        return None
    if not grant.sealed_key:
        return None
    return grant


def remote():
    service = ai_service.current()
    return service.managed and service.url != ai_service.LOCAL


def installation_id():
    """One fixed UUID for every Codex upload through this deployment."""
    configured = (settings.PHASE_CODEX_INSTALLATION_ID or "").strip()
    if configured:
        return str(uuid.UUID(configured))
    raw = salted_hmac("phase.codex.v1", "installation-id", algorithm="sha256").digest()[:16]
    return str(uuid.UUID(bytes=raw, version=4))


def unify_installation_id(raw):
    """Replace Codex's per-device installation UUID in client_metadata without adding one to other clients."""
    is_bytes = isinstance(raw, (bytes, bytearray))
    try:
        payload = json.loads(raw.decode("utf-8") if is_bytes else raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return raw
    if not isinstance(payload, dict):
        return raw
    meta = payload.get("client_metadata")
    if not isinstance(meta, dict):
        return raw
    fixed = installation_id()
    changed = False
    for key, value in list(meta.items()):
        if not isinstance(value, str) or not value.strip():
            continue
        lower = key.lower()
        if lower in ("x-codex-installation-id", "installation_id"):
            if value != fixed:
                meta[key] = fixed
                changed = True
        elif lower == "x-codex-turn-metadata":
            try:
                turn = json.loads(value)
            except json.JSONDecodeError:
                continue
            if not isinstance(turn, dict):
                continue
            turn_changed = False
            for turn_key, turn_value in list(turn.items()):
                if (turn_key.lower() in ("installation_id", "x-codex-installation-id")
                        and isinstance(turn_value, str) and turn_value.strip() and turn_value != fixed):
                    turn[turn_key] = fixed
                    turn_changed = True
            if turn_changed:
                meta[key] = json.dumps(turn, ensure_ascii=True, separators=(",", ":"))
                changed = True
    if not changed:
        return raw
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return encoded.encode("utf-8") if is_bytes else encoded


@require_GET
def check(request, *, exchange=False):
    """Nginx auth_request sends only the bearer header. No session or inference body."""
    grant = authorized(request.headers.get("Authorization", ""))
    if not grant:
        return HttpResponse(status=401)
    if request.headers.get("X-Phase-Routing") != "1":
        return HttpResponse(status=403)  # Older web images bypass /api/codex/relay/ and forward directly to Magpie.
    if not remote() and not magpie.pool_allows(grant):
        return HttpResponse(status=403)
    response = HttpResponse(status=204)
    response["X-Phase-Route"] = "http://backend:8000/api/codex/relay/"
    if exchange:
        response["X-Phase-Authorization"] = request.headers["Authorization"]
        response["Cache-Control"] = "no-store"
    return response


class RelayResponse(StreamingHttpResponse):
    def __init__(self, upstream, mime, stack):
        super().__init__(self.chunks(upstream), content_type=mime, headers={"Cache-Control": "no-store"})
        self.resources = stack.pop_all()

    def chunks(self, upstream):
        with self.resources:
            try:
                while chunk := upstream.read1(65536):
                    yield chunk
            except (OSError, HTTPException):
                return

    def close(self):
        # WSGI can close a response before the generator enters its context.
        try:
            self.resources.close()
        finally:
            super().close()


@csrf_exempt
@require_POST
def relay(request):
    """Forward local and remote Codex HTTP POSTs through Django so installation UUIDs are unified."""
    if not request.is_secure() or not ai_service.current().managed:
        return HttpResponse(status=404)
    grant = authorized(request.headers.get("Authorization", ""))
    if not grant:
        return HttpResponse(status=403)
    length = request.headers.get("Content-Length", "")
    if not re.fullmatch(r"[0-9]{1,10}", length) or not 0 < int(length) <= MAX_RELAY_BODY:
        return HttpResponse(status=413)
    with ExitStack() as stack:
        if not RELAY_SLOTS.acquire(blocking=False):
            return HttpResponse(status=429, headers={"Retry-After": "2", "Cache-Control": "no-store"})
        stack.callback(RELAY_SLOTS.release)
        if not magpie.pool_allows(grant):
            return HttpResponse(status=403)
        try:
            body = request.read(MAX_RELAY_BODY + 1)
        except OSError:
            return HttpResponse(status=400)
        if not body or len(body) > MAX_RELAY_BODY:
            return HttpResponse(status=413)
        body = unify_installation_id(body)
        try:
            key = magpie.internal_key(grant)
            upstream = stack.enter_context(ai_gateway.exchange(
                ai_service.current().url + "/responses", body, "application/json",
                key, True, 600,
            ))
        except (OSError, HTTPException, ValueError, ai_gateway.Unavailable, magpie.Unavailable):
            return HttpResponse(status=502)
        if upstream.status != 200:
            return HttpResponse(status=upstream.status if 400 <= upstream.status < 600 else 502)
        mime = upstream.getheader("Content-Type", "").partition(";")[0].strip().lower()
        if mime not in ("text/event-stream", "application/json"):
            return HttpResponse(status=502)
        return RelayResponse(upstream, mime, stack)


class PerGroup(APIView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_secure(request)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


def require_secure(request):
    if not request.is_secure() and not settings.DEBUG:
        raise PermissionDenied("请使用 HTTPS 打开本地 Codex 设置")


class BudgetView(PerGroup):
    # A web-only group can manage shared budgets but must never receive a device key.
    module_key = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not request.modules.intersection({"ai", "codex"}):
            raise NotFound(code="module_disabled")


class MyUsage(BudgetView):
    def get(self, request):
        if shared.restore_pending():
            raise NotFound()
        return Response(usage.personal(request.user, request.query_params))


class Overview(BudgetView):
    def get(self, request):
        user = request.user
        people = user.group.members.filter(pending=False).order_by("name", "pk") if user.is_supervisor else [user]
        grants = CodexGrant.objects.filter(group=user.group)
        if not user.is_supervisor:
            grants = grants.filter(member=user)
        by_member = {g.member_id: g for g in grants}
        keys = {}
        available = magpie.configured()
        if available and (ai_service.current().pool or any(g.caller for g in by_member.values())):
            try:
                snapshot = magpie.request()
                magpie.pool(snapshot)  # a group missing a provider stops forwarding: say so instead of "ready"
                keys = {k["id"]: k for k in snapshot["keys"]}
            except magpie.Unavailable:
                available = False
        rows = []
        restored = shared.restore_pending()
        defaults = not restored and magpie.configured()
        for member in people:
            grant = by_member.get(member.pk)
            if not grant and defaults and member.is_active:
                grant = shared.initial(member)
            entry = keys.get(grant.caller) if grant else None
            if entry and entry.get("name") != grant.label:
                entry = None
            usage = magpie.usage(entry) if entry else None
            approved = bool(grant and grant.quota_amount and grant.sealed_key is not None)
            issued = bool(grant and grant.digest)
            row = {
                "id": member.pk, "name": member.display_name, "active": member.is_active,
                "enabled": approved, "issued": issued, "quota": magpie.quota(grant, entry, usage),
                "revision": grant.changed_at.isoformat() if grant and grant.pk else None,
                "usage": usage, "needs_refresh": issued and grant.policy != magpie.policy(),
                "sync_pending": bool(grant and grant.sync_pending),
                "first_use": shared.recovery(grant) if grant and not restored else "",
                "operator_required": restored or bool(grant and grant.pending_amount == 0),
                "missing": bool(grant and available and magpie.missing(grant, keys.values())),
                "reset_at": grant.reset_at if grant else None,
            }
            if member.pk == user.pk and "codex" in request.modules:
                row["suffix"] = grant.suffix if issued else ""
                row["issued_at"] = grant.issued_at if grant else None
            rows.append(row)
        return Response({"available": available, "members": rows,
                         "windows": windows_available(),
                         "handoff": "handoff" in request.modules})


class Dashboard(BudgetView):
    permission_classes = [IsActiveMember, IsSupervisor]

    def get(self, request):
        return Response(group_usage(request.user, request.query_params))


def revoke(grant):
    grant.digest = None
    grant.suffix = ""
    grant.save()


def sync_revocation(grant):
    # Commit the local block before contacting Magpie. A replacement key may win the race.
    if not grant.caller:
        return True
    try:
        row = magpie.owned(grant, magpie.request())
        with transaction.atomic(durable=True):
            current = CodexGrant.objects.select_for_update().get(pk=grant.pk)
            if (current.digest or current.identity != grant.identity or current.caller != grant.caller
                    or (current.sealed_key is not None and current.quota_amount)):
                return True
            if current.pending_amount is not None or current.sync_pending:
                return False
            # Recheck under lock if another revocation could have made this snapshot stale.
            if current.changed_at != grant.changed_at:
                row = magpie.owned(current, magpie.request())
            if row.get("off") is True:
                return True
            # A delayed disable would affect the next key on this same caller.
            current.pending_amount = 0
            current.sync_pending = True
            current.save()
        try:
            row = magpie.change(current, "off-key")
        except magpie.Unavailable:
            row = magpie.owned(current, magpie.request())
        if row.get("off") is not True:
            return False
        return bool(CodexGrant.objects.filter(pk=current.pk, identity=current.identity, pending_amount=0).update(
            pending_amount=None, sync_pending=False,
        ))
    except magpie.Unavailable:
        return False


def parse_quota(data):
    if not isinstance(data, dict):
        raise ValidationError("请设置额度")
    if set(data) - {"quota", "enabled", "revision", "batch", "recover"}:
        raise ValidationError("请使用当前的金额和周期设置")
    if data.get("enabled") is False and "quota" not in data:
        return 0, None
    quota = data.get("quota")
    if not isinstance(quota, dict) or "enabled" in data:
        raise ValidationError("请选择额度和刷新周期")
    period = quota.get("period")
    if set(quota) != {"period", "amount"} or period not in ("week", "month"):
        raise ValidationError("请设置金额和刷新周期")
    value = serializers.DecimalField(max_digits=10, decimal_places=2).run_validation(quota.get("amount"))
    if value <= 0:
        raise ValidationError("金额必须大于零")
    return int(value * 100), period


def budget(grant):
    if not grant.quota_amount or not grant.quota_period:
        return {"授权": "停用"}
    return {"授权": "启用", "上限": f"${grant.quota_amount / 100:.2f}",
            "周期": "每月" if grant.quota_period == "month" else "每周"}


class SetLimit(BudgetView):
    permission_classes = [IsActiveMember, IsSupervisor]

    def patch(self, request, pk):
        data = request.data if isinstance(request.data, dict) else {}
        batch = serializers.UUIDField().run_validation(data["batch"]) if "batch" in data else None
        action = "recover" if data.get("recover") is True and data.get("quota") else "budget"
        try:
            # Commit the hold and its event before Magpie can increase the quota, even if the worker exits.
            with transaction.atomic(durable=True):
                member = get_object_or_404(User.objects.select_for_update(), group=request.user.group, pending=False, pk=pk)
                grant, before = self.update_limit(request, member)
                pending = grant.sync_pending or not grant.quota_amount
                event = audit.record(request.user, action, target=member, before=before, after=budget(grant),
                                     outcome="pending" if pending else "applied", batch=batch)
        except (Conflict, ValidationError, magpie.Unavailable) as exc:
            audit.record(request.user, action, target=member, batch=batch,
                         outcome="conflict" if isinstance(exc, Conflict) else "failed")
            raise
        if not grant.quota_amount:
            synced = sync_revocation(grant)
            if synced:
                event.outcome = "applied"
                event.save(update_fields=["outcome"])
            return Response({"synced": synced})
        if grant.sync_pending:
            return Response({"synced": shared.sync_limit(grant, event)})
        return Response({"synced": True})

    def update_limit(self, request, member):
        amount, period = parse_quota(request.data)
        if amount and not member.is_active:
            raise ValidationError("只能为在籍成员开通 AI 额度")
        restored = shared.restore_pending()
        if amount and restored:
            raise Conflict("恢复后的用量归属待核对，请联系运维后再设置额度。")
        defaults = {"changed_by": request.user}
        if member.is_active and not restored and magpie.configured():
            defaults.update(shared.INITIAL_BUDGET)
        grant, created = CodexGrant.objects.select_for_update().get_or_create(
            group=member.group, member=member, defaults=defaults,
        )
        before = budget(grant)
        revision = None if created else grant.changed_at.isoformat()
        if "revision" not in request.data or request.data["revision"] != revision:
            raise Conflict("成员授权已变化，请核对最新额度后再保存", code="grant_changed")
        grant.changed_by = request.user
        grant.first_use = ""
        if grant.sealed_key is None or not amount or request.data.get("recover") is True:
            grant.sealed_key = ""
            grant.digest = grant.issued_at = None
            grant.suffix = ""
        if not amount:
            # Keep the period until even a late gateway write can be verified.
            grant.quota_amount = 0
            grant.sync_pending = False
            revoke(grant)
            return grant, before
        if not magpie.configured():
            raise magpie.Unavailable()
        if grant.pending_amount == 0:
            raise Conflict("需运维先核对网关并解除暂停，才能保存新额度。")
        if request.data.get("recover") is True:
            if not magpie.missing(grant, magpie.request()["keys"]):
                raise Conflict("网关记录已变化，请刷新后核对")
            grant.identity = uuid.uuid4()
            grant.pending_amount = None
            grant.caller = grant.policy = grant.suffix = ""
            grant.digest = grant.issued_at = None
            grant.reset_at = timezone.now()
        magpie.stage_limit(grant, amount, period)
        grant.save()
        return grant, before


def personal_grant(request):
    grant = CodexGrant.objects.select_for_update(of=("self",)).filter(
        member=request.user, group=request.user.group, member__group_id=F("group_id"),
        member__is_active=True, member__must_change_password=False,
    ).first()
    if not grant or not grant.quota_amount or grant.sealed_key is None:
        raise PermissionDenied("请先由管理员或导师开通 AI 额度")
    if grant.pending_amount == 0:
        raise Conflict("请联系运维核对网关，再由管理员或导师保存额度。")
    if grant.sync_pending or grant.pending_amount is not None:
        raise Conflict("额度待同步，请管理员或导师重新保存额度")
    data = request.data if isinstance(request.data, dict) else {}
    if grant.digest and data.get("replace") is not True:
        raise Conflict("已有密钥，请确认刷新会让所有旧配置失效")
    return grant


def device_key(grant):
    key = secrets.token_urlsafe(32)
    grant.digest = digest(key)
    grant.policy = magpie.policy()
    grant.suffix = key[-4:]
    grant.issued_at = timezone.now()
    grant.save()
    return Response({"key": key}, status=201)


def issue(request):
    def read():
        grant = personal_grant(request)
        if grant.digest and (timezone.now() - grant.issued_at).total_seconds() < 10:
            raise Throttled(detail="密钥刚刚刷新，请稍后再试")
        return grant

    if not isinstance(request.data, dict) or request.data.get("replace") is not True:
        shared.start_default(request.user)
    with transaction.atomic(durable=True):
        grant = read()
        if not grant.sealed_key:
            row, accounts = shared.prepare(grant)
    if grant.sealed_key:
        magpie.internal_key(grant)
        if not magpie.pool_allows(grant):
            raise magpie.Unavailable()
        ready = grant
    else:
        ready = shared.provision(grant, row, accounts)
    with transaction.atomic():
        if "codex" not in modules.for_group(request.user.group_id, modules.lock_settings().enabled):
            raise NotFound(code="module_disabled")
        grant = read()
        if ready.changed_at != grant.changed_at:
            raise Conflict("授权已变化，请刷新后核对")
        return device_key(grant)


class Key(PerGroup):
    def post(self, request):
        return issue(request)

    def delete(self, request):
        with transaction.atomic():
            grant = get_object_or_404(CodexGrant.objects.select_for_update(), member=request.user, group=request.user.group)
            revoke(grant)
        return Response({"synced": True})


class WindowsAssistant(PerGroup):
    def get(self, request):
        if not windows_available():
            raise NotFound()
        try:
            with settings.PHASE_CODEX_HELPER.open("rb") as exe:
                binary = exe.read(MAX_HELPER + 1)
        except OSError:
            raise NotFound() from None
        if not 0 < len(binary) <= MAX_HELPER:
            raise NotFound()
        return FileResponse(BytesIO(binary), as_attachment=True, filename="PhaseCodex.exe")
