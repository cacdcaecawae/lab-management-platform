"""A 6-digit code mailed to an address, to show that whoever registers (accounts.views) or resets a forgotten password
(accounts.password_reset) reads that mailbox. Kept in the cache (the database cache, shared by every worker) under
the hash of what it was asked for: no table to migrate or to clean up. `kind` keeps the two apart; a reset is asked
for by student number and address together ("<username>\\n<address>")."""

import hashlib
import secrets
import time

from django.core.cache import cache

TTL = 10 * 60  # seconds a code is good for
COOLDOWN = 60  # seconds before the same address is sent another
TRIES = 5  # wrong guesses before the code is void


def _key(email, kind):
    return f"{kind}_email_code_" + hashlib.sha256(email.strip().lower().encode()).hexdigest()


def wait(email, kind="signup"):
    """Seconds until this address may be sent another code; 0: now."""
    entry = cache.get(_key(email, kind))
    return max(0, round(COOLDOWN - (time.time() - entry["at"]))) if entry else 0


def fresh():
    """A new code, nobody's yet: keep() it once the mail carrying it has gone out."""
    return f"{secrets.randbelow(10**6):06d}"


def keep(email, code, kind="signup"):
    """The code just mailed to the address. It replaces the one before; kept only now, so that a mail that fails
    leaves the code the address already has good."""
    cache.set(_key(email, kind), {"code": code, "at": time.time(), "tries": 0}, TTL)


def forget(email, kind="signup"):
    cache.delete(_key(email, kind))


def matches(email, code, kind="signup"):
    """Whether `code` is the one last sent to the address. A wrong guess is counted, and after TRIES of them the code is
    void; a field left empty is no guess. Call outside a transaction that may roll back, or the count rolls back with
    it (the cache is a table)."""
    key, guess = _key(email, kind), str(code).strip()
    entry = cache.get(key)
    if not guess or not entry or entry["tries"] >= TRIES:
        return False
    if secrets.compare_digest(entry["code"].encode(), guess.encode()):
        return True
    entry["tries"] += 1
    cache.set(key, entry, max(1, TTL - (time.time() - entry["at"])))
    return False
