"""Optional managed challenge after repeated password failures on the same login bucket."""
import http.client
import json
from urllib.parse import urlencode

from django.conf import settings
from django.core.cache import cache
from django.http.request import split_domain_port
from rest_framework.response import Response

THRESHOLD = 3


def verify(request, token):
    if not isinstance(token, str) or not 0 < len(token) <= 2048:
        return False
    body = urlencode({"secret": settings.TURNSTILE_SECRET_KEY, "response": token})
    server = http.client.HTTPSConnection("challenges.cloudflare.com", timeout=5)
    try:
        server.request("POST", "/turnstile/v0/siteverify", body, {"Content-Type": "application/x-www-form-urlencoded"})
        result = server.getresponse()
        data = json.loads(result.read(16384)) if result.status == 200 else {}
        return (isinstance(data, dict) and data.get("success") is True and data.get("action") == "login"
                and data.get("hostname") == split_domain_port(request.get_host())[0])
    except (http.client.HTTPException, OSError, ValueError):
        return False
    finally:
        server.close()


def enabled():
    return bool(settings.TURNSTILE_SITE_KEY and settings.TURNSTILE_SECRET_KEY)


def required(bucket):
    return cache.get("challenge_" + bucket, 0) >= THRESHOLD


def failed(bucket):
    key = "challenge_" + bucket
    cache.set(key, cache.get(key, 0) + 1, 600)
    return required(bucket)


def challenge(message):
    return Response({"code": "captcha_required", "message": message, "site_key": settings.TURNSTILE_SITE_KEY},
                    status=403, headers={"Cache-Control": "no-store"})
