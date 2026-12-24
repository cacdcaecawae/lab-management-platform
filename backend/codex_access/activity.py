"""A year of usage by the day, today by the hour and 30 days by model, from Magpie's ledger.

Magpie splits a picked range of up to 60 days by the day, a longer one by the week, so a year is read in pieces.
Each figure is checked against the caller's total in the same answer. A caller that does not add up is never zero.
"""
import hashlib
import math
from datetime import timedelta
from threading import BoundedSemaphore
from time import monotonic

from django.core.cache.backends.locmem import LocMemCache
from django.utils import timezone

from core import ai_service

from . import ledger, magpie

WEEKS = 53  # the columns of squares, this week's included
PIECE = 56  # days, so the last piece has 29 to 35 and never the single day Magpie would split by the hour
SECONDS = 20
SLOTS = BoundedSemaphore(2)  # A long read holds a thread. The relay may hold four of a worker's eight.
ZERO = {"tokens": 0, "cost": 0, "calls": 0}
# Finished pieces for an hour, without caller IDs. Only a new price or a deletion at the gateway can still change them.
past = LocMemCache("ai-usage-past", {"MAX_ENTRIES": 1000})


def reader(**fixed):
    deadline = monotonic() + SECONDS

    def query(period, **params):
        remaining = deadline - monotonic()
        if remaining < .1:
            raise magpie.Unavailable()
        data = ledger.read("usage/requests", {"via": "through", "period": period, "limit": 1, **fixed, **params},
                           timeout=min(4, remaining))
        if data.get("period") != period:
            raise magpie.Unavailable()
        return data

    return query


def spread(query, period, count, callers):
    """The times of the buckets, and by active caller its use of them (None if it does not add up) and unpriced calls."""
    data = query(period)
    series, times = ledger.buckets(data, count)
    result = {}
    totals = ledger.totals(data, callers)
    for caller in callers:
        total = totals.get(caller)
        points = ledger.points(series, caller, total or ZERO)
        if total is None and points is not None:
            continue
        if points is None and len(callers) > 1:
            # Magpie limits each series dimension to 24 entries. The period totals retain every caller.
            try:
                own = query(period, callerKey=caller)
                series_of_own, same = ledger.buckets(own, count)
                total = ledger.totals(own, callers).get(caller)
                if same == times and total:
                    points = ledger.points(series_of_own, caller, total)
            except magpie.Unavailable:
                pass
        result[caller] = points, total and total["unpriced"]
    return times, result


def piece(query, start, end, callers):
    """Each caller's days with use and unpriced calls, in the order given. None for one that does not add up."""
    dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    times, found = spread(query, f"{start}..{end}", len(dates), callers)
    if [t.date() for t in times] != dates:
        raise magpie.Unavailable()
    rows = []
    for caller in callers:
        points, unpriced = found.get(caller, ([], 0))
        rows.append(None if points is None else (
            [{"date": date, "tokens": p["tokens"], "cost": p["cost"]} for date, p in zip(dates, points)
             if p["tokens"] or p["cost"]], unpriced))
    return rows


def models(query, period, caller):
    """The caller's use by model, None if it cannot be read or does not add up. The days stay valid without it."""
    try:
        data = query(period, callerKey=caller)
        total = ledger.totals(data, [caller]).get(caller, ZERO)
        parts = data["by"].get("modelAt")
        if not isinstance(parts, list) or not all(isinstance(p, dict) and magpie.cost(p) is not None for p in parts):
            return None
        rows = {}
        for part in parts:
            name = part["id"] if ledger.model_id(part.get("id")) else ledger.OLD_MODEL
            row = rows.setdefault(name, {"model": name, "tokens": 0, "cost": 0})
            row["tokens"] += ledger.tokens(part)
            row["cost"] += magpie.cost(part)
    except magpie.Unavailable:
        return None
    same = (sum(r["tokens"] for r in rows.values()) == total["tokens"]
            and math.isclose(sum(r["cost"] for r in rows.values()), total["cost"], abs_tol=1e-9))
    return list(rows.values()) if same else None


def read(callers):
    """Today's date at the gateway, the activity of somebody without any use, and by caller its own, None if unknown."""
    if not callers:
        now = timezone.localtime()
        return now.date(), {"days": [], "hours": [ZERO] * (now.hour + 1), "models": [], "unpriced": 0}, {}
    if not SLOTS.acquire(timeout=4):
        raise magpie.Unavailable()
    try:
        return collect(callers)
    finally:
        SLOTS.release()


def collect(callers):
    query = reader(**({"callerKey": callers[0]} if len(callers) == 1 else {}))
    # The gateway's zone decides where a day begins, so its "today" is the last one.
    times, today = spread(query, "today", 24, callers)
    now = timezone.now()
    to = now.astimezone(times[0].tzinfo).date()
    ledger.check_hours(times, to)
    passed = sum(t <= now for t in times)
    idle = {"days": [], "hours": [ZERO] * passed, "models": [], "unpriced": 0}
    result = {caller: {**idle, "days": []} for caller in callers}
    for caller, (points, _) in today.items():
        result[caller] = {**result[caller], "hours": points[:passed]} if points else None
    source = ai_service.current().url
    start = to - timedelta(days=to.weekday() + 7 * (WEEKS - 1))
    while start <= to:
        end = min(start + timedelta(days=PIECE - 1), to)
        key = hashlib.sha256(repr((source, start, end, callers)).encode()).hexdigest()
        found = past.get(key)
        if found is None:
            found = piece(query, start, end, callers)
            if end < to and None not in found:
                past.set(key, found, 3600)
        for caller, part in zip(callers, found):
            row = result[caller]
            if row is None or part is None:
                result[caller] = None
                continue
            row["days"] += part[0]
            row["unpriced"] += part[1]
        start = end + timedelta(days=1)
    month = to - timedelta(days=29)
    for caller, row in result.items():
        if row and row["days"] and row["days"][-1]["date"] >= month:
            row["models"] = models(query, f"{month}..{to}", caller)
    return to, idle, result
