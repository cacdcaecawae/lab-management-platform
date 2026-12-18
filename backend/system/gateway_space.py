"""Read at most eight daily totals from the host. Never open the gateway ledger."""
import re
from datetime import datetime, timezone

from django.conf import settings

DAY = 86400
BAD = {"state": "invalid"}


def gateway_space(now):
    path = settings.PHASE_CODEX_HELPER.with_name("gateway-space")
    try:
        with path.open("rb") as f:
            raw = f.read(1025)
    except FileNotFoundError:
        return None
    except OSError:
        return BAD
    rows = raw.splitlines()
    if len(raw) > 1024 or not 1 <= len(rows) <= 8:
        return BAD
    samples = []
    for row in rows:
        if not re.fullmatch(rb"[1-9][0-9]{9}( (0|[1-9][0-9]{0,15})){3}", row):
            return BAD
        stamp, ledger, free, total = map(int, row.split())
        if not 0 < total < 2**53 or max(ledger, free) > total:
            return BAD
        if samples and stamp // DAY <= samples[-1][0] // DAY:
            return BAD
        samples.append((stamp, ledger, free, total))

    stamp, ledger, free, total = samples[-1]
    age = now.timestamp() - stamp
    if age < -300:
        return BAD
    days_left = None
    stale = age > 26 * 3600
    if not stale and len(samples) == 8 and all(
        t // DAY == stamp // DAY - 7 + i and capacity == total and (not i or size >= samples[i-1][1])
        for i, (t, size, _, capacity) in enumerate(samples)
    ):
        start, initial, available, _ = samples[0]
        # A cleanup elsewhere on this disk can temporarily offset a growing ledger.
        growth = max(ledger - initial, available - free)
        if growth > 0:
            days_left = free * (stamp - start) // (growth * DAY)
    low = free * 5 < total or (days_left is not None and days_left < 30)
    return {
        "state": "stale" if stale else "low" if low else "ok",
        "at": datetime.fromtimestamp(stamp, timezone.utc), "ledger_bytes": ledger,
        "free_bytes": free, "total_bytes": total, "days_left": days_left,
    }
