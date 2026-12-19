"""The gateway identity behind a member's browser and devices."""
from django.conf import settings
from django.db import transaction
from django.db.models import F
from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from core import ai_service, modules
from core.exceptions import Conflict

from . import magpie
from .models import CodexGrant

INITIAL_BUDGET = {"quota_period": "month", "quota_amount": 1000, "sealed_key": ""}  # cents


def restore_pending():
    # The host retains the pre-restore database when it has unmatched caller identities.
    try:
        (settings.PHASE_CODEX_DIR / "reconcile").stat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def initial(user):
    # An unsaved grant has no revision, caller or spend. Even a paused grant overrides it.
    return CodexGrant(group_id=user.group_id, member=user, changed_by=user, **INITIAL_BUDGET)


def unassigned(user):
    return (user.is_active and not user.pending and not user.must_change_password and user.group_id is not None
            and not CodexGrant.objects.filter(group_id=user.group_id, member=user).exists())


def has_default(user):
    return unassigned(user) and magpie.configured() and not restore_pending()


@transaction.atomic
def sync_limit(grant, event=None):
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
    current.save()
    synced = current.pending_amount is None and bool(current.quota_amount)
    if synced and event:
        event.outcome = "applied"
        event.save(update_fields=["outcome"])
    return synced


def start_default(user):
    if not unassigned(user):
        return
    # Serialize with the first manual edit and the other channel. Commit the hold before adding a caller.
    with transaction.atomic(durable=True):
        member = User.objects.select_for_update().filter(pk=user.pk, group_id=user.group_id).first()
        if not member or not unassigned(member):
            return
        if restore_pending():
            raise Conflict("恢复后的用量归属待核对，请联系运维后再设置额度。")
        if not magpie.configured():
            raise magpie.Unavailable()
        grant = initial(member)
        magpie.stage_limit(grant, grant.quota_amount, grant.quota_period)
        grant.save()
    if grant.sync_pending and not sync_limit(grant):
        raise magpie.Unavailable()


def active(user):
    return CodexGrant.objects.filter(
        group=user.group, member=user, member__group_id=F("group_id"), member__is_active=True,
        member__must_change_password=False, member__pending=False, quota_amount__gt=0, sealed_key__isnull=False,
        sync_pending=False, pending_amount__isnull=True,
    )


def prepare(grant):
    snapshot = magpie.request()
    row = magpie.confirmed_caller(grant, snapshot)
    if row is None:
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
        valid = (current.changed_at == grant.changed_at and service.url == target.url
                 and service.pool == target.pool and str(grant.group_id) in service.groups)
        if valid:
            current.sealed_key = magpie.key_cipher(current).encrypt(secret.encode()).decode()
        current.pending_amount = None
        current.sync_pending = False
        current.save()
    if not valid:
        raise Conflict("授权已变化，请刷新后核对")
    return current


def for_web(user, *, existing_only=False):
    if not existing_only:
        start_default(user)
    with transaction.atomic(durable=True):
        grant = active(user).select_for_update(of=("self",)).first()
        if existing_only and (not grant or not grant.sealed_key):
            return None
        if not grant:
            raise PermissionDenied("请先让管理员或导师开通 AI 额度")
        if not grant.sealed_key:
            row, accounts = prepare(grant)
    if not grant.sealed_key:
        grant = provision(grant, row, accounts)
    elif not magpie.pool_allows(grant):
        raise magpie.Unavailable()
    return grant, magpie.internal_key(grant)
