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
from core import ai_gateway, ai_service, modules
from core.exceptions import Conflict
from core.permissions import IsActiveMember, IsAdvisor

from . import magpie
from .models import CodexGrant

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
        digest=digest(token[1]), policy=magpie.policy(), monthly_tokens__gt=0, sync_pending=False,
        unconfirmed_tokens__isnull=True,
        group_id=F("member__group_id"), member__is_active=True, member__must_change_password=False,
    ).first()
    if not grant or "codex" not in modules.for_user(grant.member):
        return None
    return grant


def remote():
    service = ai_service.current()
    return service.managed and service.url != ai_service.LOCAL


@require_GET
def check(request):
    """Nginx auth_request sends only the bearer header. No session or inference body."""
    grant = authorized(request)
    if not grant:
        return HttpResponse(status=401)
    response = HttpResponse(status=204)
    if remote():
        if request.headers.get("X-Phase-Routing") != "1":
            return HttpResponse(status=403)  # Older web images always forward to the local gateway.
        response["X-Phase-Route"] = "http://backend:8000/api/codex/relay/"
    elif magpie.pool_allows(grant):
        response["X-Phase-Route"] = "http://magpie:3425/v1/responses"
    else:
        return HttpResponse(status=403)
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
            upstream = stack.enter_context(ai_gateway.exchange(
                ai_service.current().url + "/responses", request, "application/json",
                request.headers["Authorization"].split()[1], True, 600,
            ))
        except (OSError, HTTPException, ValueError, ai_gateway.Unavailable):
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


class Overview(PerGroup):
    def get(self, request):
        user = request.user
        people = user.group.members.filter(pending=False).order_by("name", "pk") if user.is_advisor else [user]
        grants = CodexGrant.objects.filter(group=user.group)
        if not user.is_advisor:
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
        for member in people:
            grant = by_member.get(member.pk)
            entry = keys.get(grant.caller) if grant else None
            usage = magpie.usage(entry) if entry and entry.get("name") == grant.label else None
            issued = bool(grant and grant.digest)
            row = {
                "id": member.pk, "name": member.display_name, "active": member.is_active,
                "monthly_tokens": grant.monthly_tokens if grant else 0, "issued": issued,
                "usage": usage, "needs_refresh": issued and grant.policy != magpie.policy(),
                "sync_pending": bool(grant and grant.sync_pending),
                "operator_required": restored or bool(grant and grant.unconfirmed_tokens == 0),
                "missing": bool(grant and available and magpie.missing(grant, keys.values())),
                "reset_at": grant.reset_at if grant else None,
            }
            if member.pk == user.pk:
                row["suffix"] = grant.suffix if issued else ""
                row["issued_at"] = grant.issued_at if grant else None
                row["setup_pending"] = bool(grant and grant.ticket_digest and grant.ticket_until
                                            and grant.ticket_until > timezone.now())
            rows.append(row)
        return Response({"available": available, "models": ai_service.current().codex_models, "members": rows,
                         "windows": windows_available(),
                         "handoff": "handoff" in request.modules})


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
            if current.digest or current.identity != grant.identity or current.caller != grant.caller:
                return True
            if current.unconfirmed_tokens is not None or current.sync_pending:
                return False
            # Recheck under lock if another revocation could have made this snapshot stale.
            if current.changed_at != grant.changed_at:
                row = magpie.owned(current, magpie.request())
            if row.get("off") is True:
                return True
            # A delayed disable would affect the next key on this same caller.
            current.unconfirmed_tokens = 0
            current.sync_pending = True
            current.save()
        try:
            row = magpie.change(current, "off-key")
        except magpie.Unavailable:
            row = magpie.owned(current, magpie.request())
        if row.get("off") is not True:
            return False
        return bool(CodexGrant.objects.filter(pk=current.pk, identity=current.identity, unconfirmed_tokens=0).update(
            unconfirmed_tokens=None, sync_pending=False,
        ))
    except magpie.Unavailable:
        return False


class SetLimit(PerGroup):
    permission_classes = [IsActiveMember, IsAdvisor]

    def patch(self, request, pk):
        # Commit the hold before Magpie can increase the quota, even if the worker exits mid-write.
        with transaction.atomic(durable=True):
            grant = self.update_limit(request, pk)
        if not grant.monthly_tokens:
            return Response({"synced": sync_revocation(grant)})
        if grant.sync_pending:
            with transaction.atomic():
                current = CodexGrant.objects.select_for_update().get(pk=grant.pk)
                if current.identity != grant.identity or current.unconfirmed_tokens != grant.monthly_tokens:
                    raise Conflict("授权已变化，请刷新后核对")
                if not current.monthly_tokens:
                    # Paused before the request left Phase.
                    current.unconfirmed_tokens = None
                elif magpie.write_limit(current):
                    current.sync_pending = False
                    current.unconfirmed_tokens = None
                else:
                    current.ticket_digest = current.ticket_until = None
                current.save()
                return Response({"synced": current.unconfirmed_tokens is None and bool(current.monthly_tokens)})
        return Response({"synced": True})

    def update_limit(self, request, pk):
        member = get_object_or_404(User.objects.select_for_update(), group=request.user.group, pending=False, pk=pk)
        if not isinstance(request.data, dict):
            raise ValidationError("请输入月额度")
        amount = serializers.IntegerField(min_value=0, max_value=10**10).run_validation(request.data.get("monthly_tokens"))
        if amount and not member.is_active:
            raise ValidationError("只能为在籍成员开通本地使用")
        if amount and restore_pending():
            raise Conflict("恢复后的用量归属待核对，请联系运维后再设置额度。")
        grant, _ = CodexGrant.objects.select_for_update().get_or_create(
            group=member.group, member=member, defaults={"changed_by": request.user}
        )
        grant.changed_by = request.user
        grant.monthly_tokens = amount
        grant.sync_pending = False
        if not amount:
            revoke(grant)
            return grant
        if not magpie.configured():
            raise magpie.Unavailable()
        if grant.unconfirmed_tokens == 0:
            raise Conflict("需运维先核对网关并解除暂停，才能保存新额度。")
        if request.data.get("recover") is True:
            if not magpie.missing(grant, magpie.request()["keys"]):
                raise Conflict("网关记录已变化，请刷新后核对")
            grant.identity = uuid.uuid4()
            grant.unconfirmed_tokens = None
            grant.caller = grant.policy = grant.suffix = ""
            grant.digest = grant.issued_at = grant.ticket_digest = grant.ticket_until = None
            grant.reset_at = timezone.now()
        magpie.stage_limit(grant)
        grant.save()
        return grant


def lock_for_ticket(request, key):
    if key not in modules.for_group(request.user.group_id, modules.lock_settings().enabled):
        raise NotFound(code="module_disabled")


def personal_grant(request):
    grant = CodexGrant.objects.select_for_update(of=("self",)).filter(
        member=request.user, group=request.user.group, member__group_id=F("group_id"),
        member__is_active=True, member__must_change_password=False,
    ).first()
    if not grant or not grant.monthly_tokens:
        raise PermissionDenied("请先由导师开通本地 Codex")
    if grant.unconfirmed_tokens == 0:
        raise Conflict("请联系运维核对网关，再由导师保存额度。")
    if grant.sync_pending or grant.unconfirmed_tokens is not None:
        raise Conflict("额度待同步，请导师重新保存额度")
    data = request.data if isinstance(request.data, dict) else {}
    if grant.digest and data.get("replace") is not True:
        raise Conflict("已有密钥，请确认刷新会让所有旧配置失效")
    if grant.ticket_digest and grant.ticket_until and grant.ticket_until > timezone.now() and data.get("replace_setup") is not True:
        raise Conflict("已有未激活的配置包，请刷新页面并确认将其作废")
    return grant


def activation_grant(ticket):
    grant = CodexGrant.objects.select_related("member").select_for_update(of=("self",)).filter(
        ticket_digest=digest(ticket), ticket_until__gt=timezone.now(), monthly_tokens__gt=0, sync_pending=False,
        unconfirmed_tokens__isnull=True,
        group_id=F("member__group_id"), member__is_active=True, member__must_change_password=False,
    ).first()
    if not grant or "codex" not in modules.for_user(grant.member):
        raise PermissionDenied("激活码已失效，请重新下载")
    return grant


def issue(request, ticket=None):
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
            return Response({"code": "limit_unconfirmed", "message": "额度未确认，已暂停使用。请导师核对网关额度。"}, status=503)
        # After the quota check, before the hold: a mistyped account group must not leave the member waiting for ops.
        accounts = magpie.pool(snapshot)
        # Policy changes and rotation can both arrive late, including after a worker exit.
        grant.unconfirmed_tokens = 0
        revoke(grant)
    try:
        key = magpie.rotate(grant, row, accounts)
    except magpie.Unavailable:
        return Response({"code": "rotation_unconfirmed",
                         "message": "未能确认密钥刷新，旧配置已停用。请联系运维核对网关。"}, status=503)
    with transaction.atomic():
        selected = modules.lock_settings().enabled
        current = CodexGrant.objects.select_for_update().get(pk=grant.pk)
        if current.identity != grant.identity or current.unconfirmed_tokens != 0:
            raise Conflict("授权已变化，请刷新后核对")
        current.unconfirmed_tokens = None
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
