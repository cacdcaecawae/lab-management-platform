"""A 6-digit code mailed to an address, to show that whoever registers reads that mailbox (accounts.views). Kept in the
cache (the database cache, shared by every worker) under the address's hash: no table to migrate or to clean up."""

import hashlib
import secrets
import time

from django.core.cache import cache

TTL = 10 * 60  # seconds a code is good for
COOLDOWN = 60  # seconds before the same address is sent another
TRIES = 5  # wrong guesses before the code is void


def _key(email):
    return "signup_email_code_" + hashlib.sha256(email.strip().lower().encode()).hexdigest()


def wait(email):
    """Seconds until this address may be sent another code; 0: now."""
    entry = cache.get(_key(email))
    return max(0, round(COOLDOWN - (time.time() - entry["at"]))) if entry else 0


def issue(email):
    """A new code for the address, replacing the one before."""
    code = f"{secrets.randbelow(10**6):06d}"
    cache.set(_key(email), {"code": code, "at": time.time(), "tries": 0}, TTL)
    return code


def forget(email):
    cache.delete(_key(email))


def matches(email, code):
    """Whether `code` is the one last sent to the address. A wrong guess is counted, and after TRIES of them the code is
    void. Call outside a transaction that may roll back, or the count rolls back with it (the cache is a table)."""
    key = _key(email)
    entry = cache.get(key)
    if not entry or entry["tries"] >= TRIES:
        return False
    if secrets.compare_digest(entry["code"].encode(), str(code).strip().encode()):
        return True
    entry["tries"] += 1
    cache.set(key, entry, max(1, TTL - (time.time() - entry["at"])))
    return False
