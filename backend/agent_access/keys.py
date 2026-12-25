"""Connect codes, keys and file tokens. Whatever a request brings, find() decides whether it still acts for a member."""
import hashlib
import re
import secrets
from datetime import timedelta

from django.core import signing
from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone
from django.utils.crypto import salted_hmac

from accounts.models import User
from accounts.two_factor import notify
from core import modules

from .models import AgentKey

CODE_SECONDS = 600
UNUSED = timedelta(minutes=10)  # a key whose client never got through ends by itself
LIFE = timedelta(days=90)
FILE_SECONDS = 2 * 3600  # Nginx passes an upload on only when it is complete, so a slow line needs the time
SALT = "phase.agent.file"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def stamp(user):
    """What a key is bound to. Unlike two_factor.stamp it stays the same when the member verifies the address already
    given or a manager corrects the login name: neither signs out the member's browsers."""
    return salted_hmac(SALT, f"{user.pk}\n{user.password}\n{user.email}\n{user.totp_enabled_at}").hexdigest()


def allowed(user):
    """Ops accounts stay out even when one was put in a group."""
    return (user.is_active and not user.pending and not user.must_change_password and not user.is_superuser
            and "agent" in modules.for_user(user))


def new_code(user):
    """Holds the account as it is now: a password changed before the code is used ends the code as well."""
    while (code := secrets.token_urlsafe(32)).startswith("-"):  # PowerShell would take it for the name of a parameter
        pass
    cache.set(f"agent_code_{digest(code)}", [user.pk, user.group_id, stamp(user)], CODE_SECONDS)
    return code


@transaction.atomic
def redeem(code, client, computer):
    """(member, key), or None. Of two requests with the same code only one deletes the row and goes on."""
    entry = cache.get(f"agent_code_{digest(code)}")
    if not entry or not cache.delete(f"agent_code_{digest(code)}"):
        return None
    pk, group, seal = entry
    user = User.objects.select_for_update().filter(pk=pk, group_id=group).first()
    if not user or not allowed(user) or stamp(user) != seal:
        return None
    # Deleted, not updated: file tokens carry the row's id and must end with the old key.
    AgentKey.objects.filter(member=user, client=client, computer=computer).delete()
    token = secrets.token_urlsafe(32)
    row = AgentKey.objects.create(member=user, group_id=group, client=client, computer=computer, digest=digest(token),
                                  stamp=seal, expires_at=timezone.now() + UNUSED)
    notify(user, "AI 工具已接入", f"{row.get_client_display()}（{computer}）已接入您的 Phase 账号，可在「账号与安全」断开。")
    return user, token


def find(**where):
    key = AgentKey.objects.select_related("member").filter(expires_at__gt=timezone.now(), **where).first()
    if not key or key.group_id != key.member.group_id or key.stamp != stamp(key.member) or not allowed(key.member):
        return None
    return key


def bearer(request):
    return request.headers.get("Authorization", "").removeprefix("Bearer ")


def from_header(request):
    token = bearer(request)
    return find(digest=digest(token)) if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) else None


def used(key):
    now = timezone.now()
    if not key.seen_at:
        AgentKey.objects.filter(pk=key.pk).update(seen_at=now, expires_at=now + LIFE)
    elif key.seen_at < now - timedelta(minutes=1):
        AgentKey.objects.filter(pk=key.pk).update(seen_at=now)


def sign(key, kind, **target):
    return signing.dumps({"key": key.pk, "kind": kind, **target}, salt=SALT, compress=True)


def signed(request, kind):
    """(key, target) of a file token in the header, or None."""
    try:
        target = signing.loads(bearer(request), salt=SALT, max_age=FILE_SECONDS)
    except signing.BadSignature:
        return None
    if target.pop("kind") != kind:
        return None
    key = find(pk=target.pop("key"))
    return (key, target) if key else None


@receiver(post_save, sender=User)
def end_keys(sender, instance, created, raw, **kwargs):
    """Deleted, so that an account switched off and on again does not bring old keys back."""
    if created or raw:
        return
    rows = AgentKey.objects.filter(member_id=instance.pk)
    if instance.is_active and not instance.must_change_password:
        rows = rows.exclude(group_id=instance.group_id, stamp=stamp(instance))
    rows.delete()
