"""Group-only usage from Magpie. Never cache the site ledger, caller IDs or account directory."""
import hashlib

from django.core.cache.backends.locmem import LocMemCache
from django.utils import timezone
from rest_framework.exceptions import NotFound

from core import ai_service

from . import activity, magpie, shared
from .models import CodexGrant
from .pool import allowance

cache = LocMemCache("ai-group-insights", {"MAX_ENTRIES": 64})


def overview(user, params):
    service = ai_service.current()
    if params:
        raise NotFound()
    people = list(user.group.members.filter(pending=False).order_by("name", "pk"))
    grants = {g.member_id: g for g in CodexGrant.objects.filter(group_id=user.group_id)}
    defaults = magpie.configured() and not shared.restore_pending()
    revision = (ai_service.site().revision, user.group_id, service.models, defaults, timezone.localdate(),
                [(p.pk, p.display_name, p.is_active) for p in people],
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
        grant = grants.get(person.pk)
        if not grant and defaults and person.is_active:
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
        rows.append((person.is_active, caller, {"id": person.pk, "name": person.display_name, "quota": quota}))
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
