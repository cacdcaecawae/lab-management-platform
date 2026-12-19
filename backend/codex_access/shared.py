"""The gateway identity behind a member's browser and devices."""
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from core import ai_service, modules
from core.exceptions import Conflict

from . import magpie
from .models import CodexGrant

INITIAL_BUDGET = {"quota_period": "month", "quota_amount": 1000, "sealed_key": ""}  # cents
# Only a completed, unsuccessful attempt can enter review. "opening" may still have a writer.
REVIEW = ("create", "limit", "key")
PENDING_MESSAGE = "首次开通尚未确认，请稍后重试。仍无法开通时请联系运维核对。"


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


def recovery(grant):
    if (grant.first_use not in (*REVIEW, "retry") or not grant.sync_pending
            or grant.sealed_key != "" or grant.digest or grant.issued_at or grant.reset_at
            or grant.changed_by_id != grant.member_id or grant.policy != magpie.policy()
            or grant.quota_amount != INITIAL_BUDGET["quota_amount"] or grant.quota_period != "month"):
        return ""
    pending = {"create": 0, "limit": grant.quota_amount, "key": 0, "retry": None}
    if (grant.pending_amount != pending[grant.first_use]
            or (grant.first_use != "retry" and bool(grant.caller) != (grant.first_use != "create"))):
        return ""
    return "review" if grant.first_use == "key" else "retry"


def member_recovery(user):
    grant = CodexGrant.objects.filter(member=user, group_id=user.group_id, sync_pending=True).first()
    return recovery(grant) if grant and not restore_pending() else ""


def reconcile(grant, *, checked=False):
    """Recheck a failed first use under the grant lock. No gateway write or credential issuance here."""
    if not recovery(grant) or restore_pending():
        raise Conflict("授权已变化，请刷新后核对")
    stage = grant.first_use
    if stage == "key" and not checked:
        raise Conflict("请联系运维核对首次开通的密钥。")
    snapshot = magpie.request()
    row = None
    if grant.caller or any(k.get("name") == grant.label for k in snapshot["keys"]):
        row = magpie.owned(grant, snapshot)
        if row.get("off") or (stage != "key" and not magpie.initial_caller(row, grant)):
            raise Conflict("网关授权状态已变化，请联系运维核对。")
        grant.caller = row["id"]
    confirmed = row is not None and magpie.matches_limit(row, grant, grant.quota_amount)
    if not confirmed:
        if stage == "key":
            raise Conflict("网关额度与首次开通不符，请联系运维核对。")
        # A late create proves that no limit was sent. A missing caller or limit proves nothing.
        if not checked and stage != "retry" and not (stage == "create" and row):
            raise Conflict(PENDING_MESSAGE, code="first_use_pending")
    grant.pending_amount = None
    grant.sync_pending = not confirmed
    grant.first_use = "opening" if confirmed else "retry"


@transaction.atomic
def sync_limit(grant, event=None):
    current = CodexGrant.objects.select_for_update().get(pk=grant.pk)
    if (current.identity != grant.identity or current.pending_amount != grant.quota_amount
            or current.quota_period != grant.quota_period or (current.quota_amount and current.first_use != grant.first_use)):
        raise Conflict("授权已变化，请刷新后核对")
    if not current.quota_amount:
        # Paused before the request left Phase.
        current.pending_amount = None
    elif magpie.write_limit(current):
        current.sync_pending = False
        current.pending_amount = None
    elif current.first_use:
        current.first_use = "retry" if current.pending_amount is None else ("limit" if current.caller else "create")
    current.save()
    synced = not current.sync_pending and current.pending_amount is None and bool(current.quota_amount)
    if synced and event:
        event.outcome = "applied"
        event.save(update_fields=["outcome"])
    return synced


def start_default(user):
    if not user.is_active or user.pending or user.must_change_password or not user.group_id:
        return
    grants = CodexGrant.objects.filter(group_id=user.group_id, member=user)
    if grants.values_list("first_use", flat=True).first() in ("", "opening"):
        return
    # Serialize with the first manual edit and the other channel. Commit the hold before adding a caller.
    with transaction.atomic(durable=True):
        member = User.objects.select_for_update().filter(pk=user.pk, group_id=user.group_id).first()
        if not member or not member.is_active or member.pending or member.must_change_password:
            return
        grant = grants.select_for_update().first()
        if grant and not recovery(grant):
            return
        if restore_pending():
            raise Conflict("恢复后的用量归属待核对，请联系运维后再设置额度。")
        if not magpie.configured():
            raise magpie.Unavailable()
        if grant:
            reconcile(grant)
            if grant.sync_pending:
                grant.pending_amount = grant.quota_amount
        else:
            grant = initial(member)
            grant.policy = magpie.policy()
            magpie.stage_limit(grant, grant.quota_amount, grant.quota_period)
        grant.first_use = "opening"
        grant.save()
    if grant.sync_pending and not sync_limit(grant):
        raise magpie.Unavailable(PENDING_MESSAGE, code="first_use_pending")


def active(user):
    return CodexGrant.objects.filter(
        group=user.group, member=user, member__group_id=F("group_id"), member__is_active=True,
        member__must_change_password=False, member__pending=False, quota_amount__gt=0, sealed_key__isnull=False,
        sync_pending=False, pending_amount__isnull=True,
    )


def prepare(grant):
    snapshot = magpie.request()
    row = magpie.confirmed_caller(grant, snapshot)
    if row is None or (grant.first_use and row.get("off")):
        raise magpie.Unavailable()
    accounts = magpie.pool(snapshot)
    # Persist an uncertain write before changing anything on the gateway.
    grant.sync_pending = True
    grant.pending_amount = 0
    grant.save()
    return row, accounts


def provision(grant, row, accounts):
    target = ai_service.current()
    try:
        secret = magpie.rotate(grant, row, accounts)
    except magpie.Unavailable as error:
        if grant.first_use != "opening":
            raise
        # A lost rotation response contains a secret we cannot reconstruct by reading the caller.
        retry = isinstance(error, magpie.NotSent)
        CodexGrant.objects.filter(pk=grant.pk, changed_at=grant.changed_at, first_use="opening",
                                  pending_amount=0).update(
            first_use="opening" if retry else "key", sync_pending=not retry,
            pending_amount=None if retry else 0, changed_at=timezone.now(),
        )
        if retry:
            raise
        raise magpie.Unavailable("首次开通未完成，请联系运维核对密钥。", code="first_use_review") from None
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
        current.first_use = ""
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
