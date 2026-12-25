"""Authorizations and their tokens. Whatever a request brings, find() decides whether it still acts for a member.

No token is stored: each is signed and names its AgentKey by a random id. A copy of the database alone, or the site's
secret alone, makes none."""
import base64
import hashlib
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

CODE_SECONDS = 60
ACCESS_SECONDS = 3600
FILE_SECONDS = 2 * 3600  # Nginx passes an upload on only when it is complete, so a slow line needs the time
IDLE = timedelta(days=90)
# Two terminals renew the same token at the same moment. Counted from the renewal, not from the first use of the new
# token: a thief with a copy could renew ahead of the member, leave the new tokens unused and never be noticed.
OVERLAP = timedelta(minutes=1)
SALT = "phase.agent.token"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def stamp(user):
    """What an authorization is bound to. Unlike two_factor.stamp it stays the same when the member verifies the address
    already given or a manager corrects the login name: neither signs out the member's browsers."""
    return salted_hmac(SALT, f"{user.pk}\n{user.password}\n{user.email}\n{user.totp_enabled_at}").hexdigest()


def allowed(user):
    """Ops accounts stay out even when one was put in a group."""
    return (user.is_active and not user.pending and not user.must_change_password and not user.is_superuser
            and "agent" in modules.for_user(user))


def new_code(user, *, client_id, redirect_uri, challenge, client, system):
    """Holds the account as it is now: a password changed before the code is used ends the code as well."""
    code = secrets.token_urlsafe(32)
    cache.set(f"agent_code_{digest(code)}", {
        "member": user.pk, "group": user.group_id, "stamp": stamp(user), "client": client, "system": system,
        "asked": [client_id, redirect_uri, challenge],
    }, CODE_SECONDS)
    return code


@transaction.atomic
def redeem(code, client_id, redirect_uri, verifier):
    """The new AgentKey, or None. Of two requests with the same code only one deletes the entry and goes on."""
    name = f"agent_code_{digest(code)}"
    entry = cache.get(name)
    if not entry or not cache.delete(name):
        return None
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    if entry["asked"] != [client_id, redirect_uri, challenge]:
        return None
    user = User.objects.select_for_update().filter(pk=entry["member"], group_id=entry["group"]).first()
    if not user or not allowed(user) or stamp(user) != entry["stamp"]:
        return None
    AgentKey.objects.filter(expires_at__lte=timezone.now()).delete()
    return AgentKey.objects.create(member=user, group_id=user.group_id, client=entry["client"], system=entry["system"],
                                   registration=digest(client_id), stamp=entry["stamp"], expires_at=timezone.now() + IDLE)


def announce(key):
    where = f"（{key.system}）" if key.system else ""
    notify(key.member, "MCP 客户端已接入", f"{key.client}{where}已接入您的 Phase 账号，可在「账号与安全」断开。")


@transaction.atomic
def renew(token, client_id):
    """The AgentKey of a refresh token, one turn further, or None."""
    target = opened(token, "refresh")
    row = target and find(AgentKey.objects.select_for_update(of=("self",)), pk=target["key"], registration=digest(client_id))
    if not row:
        return None
    now = timezone.now()
    if target["turn"] == row.turn:
        row.turn, row.old_until = row.turn + 1, now + OVERLAP
    elif target["turn"] != row.turn - 1 or row.old_until < now:
        row.delete()  # used up long ago: somebody has a copy, and nobody can say who
        return None
    row.seen_at, row.expires_at = now, now + IDLE
    row.save()
    return row


def find(rows=AgentKey.objects, **where):
    key = rows.select_related("member").filter(expires_at__gt=timezone.now(), **where).first()
    if not key or key.group_id != key.member.group_id or key.stamp != stamp(key.member) or not allowed(key.member):
        return None
    return key


def sign(key, kind, **target):
    return signing.dumps({"key": str(key.pk), "kind": kind, **target}, salt=SALT, compress=True)


def tokens(key):
    return {"access_token": sign(key, "access", turn=key.turn), "token_type": "Bearer", "expires_in": ACCESS_SECONDS,
            "refresh_token": sign(key, "refresh", turn=key.turn)}


def opened(token, kind, max_age=None):
    """What a token of this kind says, or None. It says nothing about the AgentKey still being there."""
    try:
        target = signing.loads(token, salt=SALT, max_age=max_age)
    except signing.BadSignature:
        return None
    return target if target.pop("kind") == kind else None


def bearer(request):
    return request.headers.get("Authorization", "").removeprefix("Bearer ")


def from_header(request):
    """The AgentKey of an access token, marked as used."""
    target = opened(bearer(request), "access", ACCESS_SECONDS)
    key = target and find(pk=target["key"])
    if not key:
        return None
    now = timezone.now()
    if key.seen_at < now - timedelta(minutes=1):
        AgentKey.objects.filter(pk=key.pk).update(seen_at=now, expires_at=now + IDLE)
    return key


def signed(request, kind):
    """(key, target) of a file token in the header, or None."""
    target = opened(bearer(request), kind, FILE_SECONDS)
    key = target and find(pk=target.pop("key"))
    return (key, target) if key else None


def revoke(token):
    """Either token of an authorization ends all of it."""
    for kind in ("refresh", "access"):
        if target := opened(token, kind):
            AgentKey.objects.filter(pk=target["key"]).delete()


@receiver(post_save, sender=User)
def end_keys(sender, instance, created, raw, **kwargs):
    """Deleted, so that an account switched off and on again does not bring old authorizations back."""
    if created or raw:
        return
    rows = AgentKey.objects.filter(member_id=instance.pk)
    if instance.is_active and not instance.must_change_password:
        rows = rows.exclude(group_id=instance.group_id, stamp=stamp(instance))
    rows.delete()
