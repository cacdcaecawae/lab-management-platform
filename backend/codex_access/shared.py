"""The gateway identity behind a member's browser and devices."""
from django.db import transaction
from django.db.models import F
from rest_framework.exceptions import PermissionDenied

from core import ai_service, modules
from core.exceptions import Conflict

from . import magpie
from .models import CodexGrant


def active(user):
    return CodexGrant.objects.filter(
        group=user.group, member=user, member__group_id=F("group_id"), member__is_active=True,
        member__must_change_password=False, member__pending=False, quota_amount__gt=0, sealed_key__isnull=False,
        sync_pending=False, pending_amount__isnull=True,
    )


def prepare(grant):
    snapshot = magpie.request()
    row = magpie.confirmed_caller(grant, snapshot)
    if row is None or not ai_service.current().allowed_models(grant.group_id):
        raise magpie.Unavailable()
    accounts = magpie.pool(snapshot)
    # Persist an uncertain write before changing anything on the gateway.
    grant.sync_pending = True
    grant.pending_amount = 0
    grant.save()
    return row, accounts


def provision(grant, row, accounts):
    target = ai_service.current()
    secret = magpie.rotate(grant, row, accounts)
    with transaction.atomic():
        modules.lock_settings()
        current = CodexGrant.objects.select_for_update().get(pk=grant.pk)
        if current.identity != grant.identity or current.pending_amount != 0:
            raise Conflict("授权已变化，请刷新后核对")
        service = ai_service.current()
        valid = (current.changed_at == grant.changed_at and service.unified
                 and service.codex_url == target.codex_url and service.pool == target.pool
                 and service.allowed_models(grant.group_id) == target.allowed_models(grant.group_id)
                 and str(grant.group_id) in service.codex_groups)
        if valid:
            current.sealed_key = magpie.key_cipher(current).encrypt(secret.encode()).decode()
        current.pending_amount = None
        current.sync_pending = False
        current.save()
    if not valid:
        raise Conflict("授权已变化，请刷新后核对")
    return current


def for_web(user):
    with transaction.atomic(durable=True):
        grant = active(user).select_for_update(of=("self",)).first()
        if not grant:
            raise PermissionDenied("请先让管理员或导师开通 AI 额度")
        if not grant.sealed_key:
            row, accounts = prepare(grant)
    if not grant.sealed_key:
        grant = provision(grant, row, accounts)
    elif not magpie.pool_allows(grant):
        raise magpie.Unavailable()
    return grant, magpie.internal_key(grant)
