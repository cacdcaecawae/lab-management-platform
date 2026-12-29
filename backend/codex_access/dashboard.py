"""Scoped usage from Magpie. Never cache the site ledger, caller IDs or account directory."""
import hashlib

from django.core.cache.backends.locmem import LocMemCache
from django.db.models import F
from django.utils import timezone

from accounts.models import User
from core import ai_service, modules

from . import activity, magpie, shared
from .models import CodexGrant
from .pool import allowance

cache = LocMemCache("ai-group-insights", {"MAX_ENTRIES": 64})


def roster(user, *, site_wide):
    people = User.objects.filter(pending=False)
    if site_wide:
        people = people.filter(group_id__isnull=False, is_superuser=False)
    elif user.is_supervisor:
        people = people.filter(group_id=user.group_id)
    else:
        people = people.filter(pk=user.pk, group_id=user.group_id)
    grants = CodexGrant.objects.filter(member__in=people, member__group_id=F("group_id")).order_by("pk")
    members = list(people.only("group_id", "name", "username", "is_active", "must_change_password")
                   .order_by("group_id", "name", "pk"))
    # Keep both IDs even if someone changes groups between the two reads.
    return members, {(g.group_id, g.member_id): g for g in grants}


def open_groups(people):
    selected = modules.selection()
    return {pk for pk in {p.group_id for p in people} if modules.for_group(pk, selected) & {"ai", "codex"}}


def overview(user, *, site_wide):
    service = ai_service.current()
    people, grants = roster(user, site_wide=site_wide)
    defaults = open_groups(people) if magpie.configured() and not shared.restore_pending() else set()
    revision = (ai_service.site().revision, site_wide, user.group_id, service.models, defaults, timezone.localdate(),
                [(p.group_id, p.pk, p.display_name, p.is_active) for p in people],
                [(g.pk, g.identity, g.caller, g.changed_at) for g in grants.values()])
    key = hashlib.sha256(repr(revision).encode()).hexdigest()
    current = cache.get(key)
    if current is not None:
        return current
    snapshot = magpie.request()
    if len({k["id"] for k in snapshot["keys"]}) != len(snapshot["keys"]):
        raise magpie.Unavailable()
    rows, incomplete = [], False
    for person in people:
        grant = grants.get((person.group_id, person.pk))
        if not grant and person.group_id in defaults and person.is_active:
            grant = shared.initial(person)
        caller, entry = grant.caller if grant else "", None
        if caller:
            try:
                entry = magpie.owned(grant, snapshot)
            except magpie.Unavailable:
                incomplete = True
                continue
        elif not person.is_active:
            continue
        quota = None
        if grant and grant.quota_amount:
            quota = magpie.quota(grant, entry, magpie.usage(entry) if entry else None)
        row = {"id": person.pk, "name": person.display_name, "quota": quota}
        if site_wide:
            row["group_id"] = str(person.group_id)
        rows.append((person.is_active, caller, row))
    result = {"as_of": timezone.now(), "incomplete": incomplete, "to": None, "members": None, "accounts": None}
    try:
        result["accounts"] = allowance(snapshot, service.models)
    except magpie.Unavailable:
        pass
    try:
        to, idle, used = activity.read([caller for _, caller, _ in rows if caller])
        result.update(to=to, members=[])
        for active, caller, row in rows:
            own = used[caller] if caller else idle
            if own is None:
                result["incomplete"] = True
            elif active or own["days"]:  # a budget alone does not keep people who left on the list
                result["members"].append({**row, **own})
    except magpie.Unavailable:
        pass
    if result["accounts"] is not None and result["members"] is not None:
        cache.set(key, result, 20)
    return result
