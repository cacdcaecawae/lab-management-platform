import hashlib
import json
import re
import secrets
import uuid
import zipfile
from contextlib import ExitStack
from datetime import timedelta
from http.client import HTTPException
from io import BytesIO

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.http import FileResponse, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, Throttled, ValidationError
from rest_framework.permissions import AllowAny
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


def restore_pending():
    # The host retains the pre-restore database when it has unmatched caller identities.
    try:
        settings.PHASE_CODEX_HELPER.with_name("reconcile").stat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def windows_available():
    path = settings.PHASE_CODEX_HELPER
    try:
        return path.is_file() and 0 < path.stat().st_size <= MAX_HELPER
    except OSError:
        return False


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def authorized(request):
    token = re.fullmatch(r"Bearer ([!-~]{32,192})", request.headers.get("Authorization", ""), re.I)
    if not token or not magpie.configured():
        return None
    grant = CodexGrant.objects.select_related("member").filter(
        digest=digest(token[1]), policy=magpie.policy(), quota_amount__gt=0, sync_pending=False,
        pending_amount__isnull=True,
        group_id=F("member__group_id"), member__is_active=True, member__must_change_password=False,
    ).first()
    if not grant or "codex" not in modules.for_user(grant.member):
        return None
    if ai_service.current().unified and not grant.sealed_key:
        return None
    return grant


def remote():
    service = ai_service.current()
    return service.managed and service.url != ai_service.LOCAL


@require_GET
def check(request, *, exchange=False):
    """Nginx auth_request sends only the bearer header. No session or inference body."""
    grant = authorized(request)
    if not grant:
        return HttpResponse(status=401)
    response = HttpResponse(status=204)
    auth = request.headers["Authorization"]
    if remote():
        if request.headers.get("X-Phase-Routing") != "1":
            return HttpResponse(status=403)  # Older web images always forward to the local gateway.
        response["X-Phase-Route"] = "http://backend:8000/api/codex/relay/"
    elif magpie.pool_allows(grant):
        if ai_service.current().unified:
            if not exchange:
                return HttpResponse(status=403)
            try:
                auth = "Bearer " + magpie.internal_key(grant)
            except magpie.Unavailable:
                return HttpResponse(status=503)
        response["X-Phase-Route"] = "http://magpie:3425/v1/responses"
    else:
        return HttpResponse(status=403)
    if exchange:
        response["X-Phase-Authorization"] = auth
        response["Cache-Control"] = "no-store"
    return response


@csrf_exempt
@require_POST
def relay(request):
    """Only remote Magpie traffic uses Django, so IP certificates and DNS are checked as for web chat."""
    if not request.is_secure() or not remote():
        return HttpResponse(status=404)
    grant = authorized(request)
    if not grant or not magpie.pool_allows(grant):
        return HttpResponse(status=403)
    length = request.headers.get("Content-Length", "")
    if not re.fullmatch(r"[0-9]{1,10}", length) or not 0 < int(length) <= 32 * 1024**2:
        return HttpResponse(status=413)
    with ExitStack() as stack:
        try:
            key = magpie.internal_key(grant) if ai_service.current().unified else request.headers["Authorization"].split()[1]
            upstream = stack.enter_context(ai_gateway.exchange(
                ai_service.current().url + "/responses", request, "application/json",
                key, True, 600,
            ))
        except (OSError, HTTPException, ValueError, ai_gateway.Unavailable, magpie.Unavailable):
            return HttpResponse(status=502)
        if upstream.status != 200:
            return HttpResponse(status=upstream.status if 400 <= upstream.status < 600 else 502)
        mime = upstream.getheader("Content-Type", "").partition(";")[0].strip().lower()
        if mime not in ("text/event-stream", "application/json"):
            return HttpResponse(status=502)
        resources = stack.pop_all()

    def chunks():
        with resources:
            try:
                while chunk := upstream.read1(65536):
                    yield chunk
            except (OSError, HTTPException):
                return

    return StreamingHttpResponse(chunks(), content_type=mime, headers={"Cache-Control": "no-store"})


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
        if "codex" not in request.modules and not (ai_service.current().unified and "ai" in request.modules):
            raise NotFound(code="module_disabled")


class MyUsage(BudgetView):
    def get(self, request):
        if not ai_service.current().unified or restore_pending():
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
        restored = restore_pending()
        service = ai_service.current()
        for member in people:
            grant = by_member.get(member.pk)
            entry = keys.get(grant.caller) if grant else None
            if entry and entry.get("name") != grant.label:
                entry = None
            usage = magpie.usage(entry, unified=service.unified) if entry else None
            approved = bool(grant and grant.quota_amount and (not service.unified or grant.sealed_key is not None))
            issued = bool(grant and grant.digest)
            row = {
                "id": member.pk, "name": member.display_name, "active": member.is_active,
                "enabled": approved, "issued": issued, "quota": magpie.quota(grant, entry, usage),
                "legacy": bool(grant and grant.quota_amount and (not approved or not grant.quota_period)),
                "revision": grant.changed_at.isoformat() if grant else None,
                "usage": usage, "needs_refresh": issued and grant.policy != magpie.policy(),
                "sync_pending": bool(grant and grant.sync_pending),
                "operator_required": restored or bool(grant and grant.pending_amount == 0),
                "missing": bool(grant and available and magpie.missing(grant, keys.values())),
                "reset_at": grant.reset_at if grant else None,
            }
            if not service.unified:
                row["monthly_tokens"] = grant.quota_amount if grant and not grant.quota_period else 0
            if member.pk == user.pk and "codex" in request.modules:
                row["suffix"] = grant.suffix if issued else ""
                row["issued_at"] = grant.issued_at if grant else None
                row["setup_pending"] = bool(grant and grant.ticket_digest and grant.ticket_until
                                            and grant.ticket_until > timezone.now())
            rows.append(row)
        return Response({"available": available, "models": service.allowed_models(user.group_id), "members": rows,
                         "unified": service.unified,
                         "windows": windows_available(),
                         "handoff": "handoff" in request.modules})


class Dashboard(BudgetView):
    permission_classes = [IsActiveMember, IsSupervisor]

    def get(self, request):
        return Response(group_usage(request.user, request.query_params))


def revoke(grant):
    grant.digest = None
    grant.suffix = ""
    grant.ticket_digest = grant.ticket_until = None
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
    if "monthly_tokens" in data:
        if any(field in data for field in ("quota", "enabled")):
            raise ValidationError("只能指定一个额度")
        amount = serializers.IntegerField(min_value=0, max_value=10**10).run_validation(data["monthly_tokens"])
        return amount, ""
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
    if not grant.quota_amount:
        return {"授权": "停用"}
    if not grant.quota_period:
        return {"授权": "启用", "每月 Token 上限（旧版）": grant.quota_amount}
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
            with transaction.atomic():
                current = CodexGrant.objects.select_for_update().get(pk=grant.pk)
                if (current.identity != grant.identity or current.pending_amount != grant.quota_amount
                        or current.quota_period != grant.quota_period):
                    raise Conflict("授权已变化，请刷新后核对")
                if not current.quota_amount:
                    # Paused before the request left Phase.
                    current.pending_amount = None
                elif magpie.write_limit(current):
                    current.sync_pending = False
                    current.pending_amount = None
                else:
                    current.ticket_digest = current.ticket_until = None
                current.save()
                synced = current.pending_amount is None and bool(current.quota_amount)
                if synced:
                    event.outcome = "applied"
                    event.save(update_fields=["outcome"])
                return Response({"synced": synced})
        return Response({"synced": True})

    def update_limit(self, request, member):
        amount, period = parse_quota(request.data)
        service = ai_service.current()
        if request.data.get("unified", False) is not service.unified or (service.unified and "monthly_tokens" in request.data):
            raise Conflict("计量方式已变化，请刷新页面")
        if amount and not member.is_active:
            raise ValidationError("只能为在籍成员开通 AI 额度")
        if amount and restore_pending():
            raise Conflict("恢复后的用量归属待核对，请联系运维后再设置额度。")
        grant, created = CodexGrant.objects.select_for_update().get_or_create(
            group=member.group, member=member, defaults={"changed_by": request.user}
        )
        before = budget(grant)
        revision = None if created else grant.changed_at.isoformat()
        if "monthly_tokens" in request.data:
            if grant.quota_period:
                raise Conflict("额度已改用新规则，请刷新后再保存")
        elif "revision" not in request.data or request.data["revision"] != revision:
            raise Conflict("成员授权已变化，请核对最新额度后再保存", code="grant_changed")
        grant.changed_by = request.user
        if service.unified and (grant.sealed_key is None or not amount or request.data.get("recover") is True):
            grant.sealed_key = ""
            grant.digest = grant.issued_at = grant.ticket_digest = grant.ticket_until = None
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
            grant.digest = grant.issued_at = grant.ticket_digest = grant.ticket_until = None
            grant.reset_at = timezone.now()
        magpie.stage_limit(grant, amount, period)
        grant.save()
        return grant, before


def lock_for_ticket(request, key):
    if key not in modules.for_group(request.user.group_id, modules.lock_settings().enabled):
        raise NotFound(code="module_disabled")


def personal_grant(request):
    grant = CodexGrant.objects.select_for_update(of=("self",)).filter(
        member=request.user, group=request.user.group, member__group_id=F("group_id"),
        member__is_active=True, member__must_change_password=False,
    ).first()
    if not grant or not grant.quota_amount or ai_service.current().unified != (grant.sealed_key is not None):
        raise PermissionDenied("请先由管理员或导师开通 AI 额度")
    if grant.pending_amount == 0:
        raise Conflict("请联系运维核对网关，再由管理员或导师保存额度。")
    if grant.sync_pending or grant.pending_amount is not None:
        raise Conflict("额度待同步，请管理员或导师重新保存额度")
    data = request.data if isinstance(request.data, dict) else {}
    if grant.digest and data.get("replace") is not True:
        raise Conflict("已有密钥，请确认刷新会让所有旧配置失效")
    if grant.ticket_digest and grant.ticket_until and grant.ticket_until > timezone.now() and data.get("replace_setup") is not True:
        raise Conflict("已有未激活的配置包，请刷新页面并确认将其作废")
    return grant


def activation_grant(ticket):
    grant = CodexGrant.objects.select_related("member").select_for_update(of=("self",)).filter(
        ticket_digest=digest(ticket), ticket_until__gt=timezone.now(), quota_amount__gt=0, sync_pending=False,
        pending_amount__isnull=True,
        group_id=F("member__group_id"), member__is_active=True, member__must_change_password=False,
    ).first()
    if (not grant or "codex" not in modules.for_user(grant.member)
            or ai_service.current().unified != (grant.sealed_key is not None)):
        raise PermissionDenied("激活码已失效，请重新下载")
    return grant


def device_key(grant):
    key = secrets.token_urlsafe(32)
    grant.digest = digest(key)
    grant.policy = magpie.policy()
    grant.suffix = key[-4:]
    grant.issued_at = timezone.now()
    grant.ticket_digest = grant.ticket_until = None
    grant.save()
    return Response({"key": key, "model": ai_service.current().allowed_models(grant.group_id)[0]}, status=201)


def shared_device(request, ticket):
    def read():
        grant = activation_grant(ticket) if ticket else personal_grant(request)
        if not ai_service.current().allowed_models(grant.group_id):
            raise PermissionDenied("请先由管理员或导师确认统一额度")
        if grant.digest and (timezone.now() - grant.issued_at).total_seconds() < 10:
            raise Throttled(detail="密钥刚刚刷新，请稍后再试")
        return grant

    with transaction.atomic(durable=True):
        grant = read()
        if grant.sealed_key:
            magpie.internal_key(grant)
            if not magpie.pool_allows(grant):
                raise magpie.Unavailable()
            return device_key(grant)
        row, accounts = shared.prepare(grant)
    ready = shared.provision(grant, row, accounts)
    with transaction.atomic():
        grant = read()
        if ready.changed_at != grant.changed_at:
            raise Conflict("授权已变化，请刷新后核对")
        return device_key(grant)


def issue(request, ticket=None):
    if ai_service.current().unified:
        return shared_device(request, ticket)
    policy = magpie.policy()
    with transaction.atomic(durable=True):
        grant = activation_grant(ticket) if ticket else personal_grant(request)
        if grant.digest and (timezone.now() - grant.issued_at).total_seconds() < 10:
            raise Throttled(detail="密钥刚刚刷新，请稍后再试")
        snapshot = magpie.request()  # one read for both checks, while the row is locked
        row = magpie.confirmed_caller(grant, snapshot)
        grant.sync_pending = True
        if row is None:
            grant.ticket_digest = grant.ticket_until = None
            grant.save()
            return Response({"code": "limit_unconfirmed", "message": "额度未确认，已暂停使用。请管理员或导师核对网关额度。"}, status=503)
        # After the quota check, before the hold: a mistyped account group must not leave the member waiting for ops.
        accounts = magpie.pool(snapshot)
        # Policy changes and rotation can both arrive late, including after a worker exit.
        grant.pending_amount = 0
        revoke(grant)
    try:
        key = magpie.rotate(grant, row, accounts)
    except magpie.Unavailable:
        return Response({"code": "rotation_unconfirmed",
                         "message": "未能确认密钥刷新，旧配置已停用。请联系运维核对网关。"}, status=503)
    with transaction.atomic():
        selected = modules.lock_settings().enabled
        current = CodexGrant.objects.select_for_update().get(pk=grant.pk)
        if current.identity != grant.identity or current.pending_amount != 0:
            raise Conflict("授权已变化，请刷新后核对")
        current.pending_amount = None
        current.sync_pending = False
        if (current.changed_at != grant.changed_at or policy != magpie.policy()
                or "codex" not in modules.for_group(grant.group_id, selected) or not magpie.configured()):
            # Revoked, paused, deactivated or routed to another gateway while rotating.
            current.save()
            return Response({"message": "授权已变化，请刷新后核对"}, status=409)
        current.digest = digest(key)
        current.policy = policy
        current.suffix = key[-4:]
        current.issued_at = timezone.now()
        current.save()
    return Response({"key": key, "model": ai_service.current().codex_models[0]}, status=201)


class Key(PerGroup):
    def post(self, request):
        return issue(request)

    def delete(self, request):
        with transaction.atomic():
            grant = get_object_or_404(CodexGrant.objects.select_for_update(), member=request.user, group=request.user.group)
            revoke(grant)
            if grant.sealed_key is not None:
                return Response({"synced": True})
        return Response({"synced": sync_revocation(grant)})


class Setup(PerGroup):
    def delete(self, request):
        canceled = CodexGrant.objects.filter(
            member=request.user, group=request.user.group, ticket_digest__isnull=False, ticket_until__gt=timezone.now(),
        ).update(ticket_digest=None, ticket_until=None)
        if not canceled:
            raise Conflict("配置包已失效或已激活，请刷新后核对密钥状态")
        return Response(status=204)

    @transaction.atomic
    def post(self, request):
        lock_for_ticket(request, "codex")
        grant = personal_grant(request)
        if not magpie.configured() or not windows_available():
            raise NotFound()
        try:
            with settings.PHASE_CODEX_HELPER.open("rb") as exe:
                binary = exe.read(MAX_HELPER + 1)
        except OSError:
            raise NotFound() from None
        if not 0 < len(binary) <= MAX_HELPER:
            raise NotFound()
        ticket = secrets.token_urlsafe(32)
        grant.ticket_digest = digest(ticket)
        grant.ticket_until = timezone.now() + timedelta(minutes=5)
        grant.save(update_fields=["ticket_digest", "ticket_until"])
        data = {"site": request.build_absolute_uri("/"), "ticket": ticket, "expires": grant.ticket_until.isoformat()}
        out = BytesIO()
        with zipfile.ZipFile(out, "w") as bundle:
            bundle.writestr("PhaseCodex.exe", binary)
            bundle.writestr("setup.json", json.dumps(data))
        out.seek(0)
        return FileResponse(out, as_attachment=True, filename="Phase-Codex.zip")


class Activate(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        require_secure(request)
        match = re.fullmatch(r"Bearer ([\w-]{43})", request.headers.get("Authorization", ""), re.ASCII)
        if not match:
            raise PermissionDenied("激活码无效")
        response = issue(request, match[1])
        response["Cache-Control"] = "private, no-store"
        return response
