"""How an AI client on a member's own computer gets its tokens: the OAuth of the MCP specification (2025-11-25).

As narrow as the clients need: public clients, an authorization code with PKCE (S256), and answers only to the computer
the browser runs on. The page the member agrees on is views.Authorize."""
import json
import re

from django.conf import settings
from django.core import signing
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from rest_framework import serializers

from core.mail import site_origin

from . import keys

CLIENT_SALT = "phase.agent.client"
CURSOR = "cursor://anysphere.cursor-mcp/oauth/callback"  # the system hands it to the Cursor installed there
# Written out instead of parsed: a browser and a parser may read an odd address differently.
LOOPBACK = re.compile(r"http://(127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?")


def secure(request):
    return request.is_secure() or settings.DEBUG


def origin(request):
    """The site's address, which the clients compare with the one they were given: SITE_URL, since a proxy in front may
    name another host. Not one left over from before HTTPS."""
    site = site_origin()
    return site if site.startswith(f"{request.scheme}://") else request.build_absolute_uri("/").rstrip("/")


def resource(request):
    return origin(request) + "/api/mcp"


def answer(body, status=200):
    return JsonResponse(body, status=status, headers={"Cache-Control": "no-store"})


def refuse(error, message=""):
    return answer({"error": error, **({"error_description": message} if message else {})}, 400)


@require_GET
def protected_resource(request):
    return answer({"resource": resource(request), "authorization_servers": [origin(request)],
                   "bearer_methods_supported": ["header"], "resource_name": "Phase"})


@require_GET
def server(request):
    site = origin(request)
    return answer({
        "issuer": site, "authorization_endpoint": f"{site}/authorize", "token_endpoint": f"{site}/api/agent/token/",
        "registration_endpoint": f"{site}/api/agent/register/", "revocation_endpoint": f"{site}/api/agent/revoke/",
        "response_types_supported": ["code"], "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"], "authorization_response_iss_parameter_supported": True,
    })


def on_this_computer(uri):
    """What identifies an address on the member's own computer, or None. A port is another one each time (RFC 8252)."""
    if uri == CURSOR:
        return uri
    found = LOOPBACK.fullmatch(uri) if isinstance(uri, str) else None
    return found and found.groups()


@csrf_exempt
@require_POST
def register(request):
    """Anybody may, so nothing is stored: the client_id is the signed registration itself."""
    if not secure(request):
        return refuse("invalid_request", "请使用 HTTPS 地址")
    try:
        body = json.loads(request.body)
        name, uris = str(body.get("client_name") or ""), body["redirect_uris"]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return refuse("invalid_client_metadata")
    # Cursor and VS Code add pages of their own sites for other editions. Left out here, those get no answer (RFC 7591, 3.2.1).
    uris = [uri for uri in uris if on_this_computer(uri)] if isinstance(uris, list) else []
    if not 1 <= len(uris) <= 5:
        return refuse("invalid_redirect_uri", "只能接入本机上的客户端")
    # Claude Code adds the name the member gave the server: "Claude Code (phase)".
    name = re.sub(r" \([^()]*\)$", "", "".join(c for c in name if c.isprintable()).strip())[:64] or "MCP 客户端"
    return answer({
        "client_id": signing.dumps([name, uris], salt=CLIENT_SALT, compress=True), "client_name": name, "redirect_uris": uris,
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"], "token_endpoint_auth_method": "none",
    }, 201)


class Asked(serializers.Serializer):
    """What a client sends the browser with. A mistake is shown on the page, never sent on to an address it names."""

    response_type = serializers.ChoiceField(["code"])
    client_id = serializers.CharField(max_length=4000)
    redirect_uri = serializers.CharField(max_length=500)
    code_challenge = serializers.RegexField(r"\A[A-Za-z0-9_-]{43}\Z")
    code_challenge_method = serializers.ChoiceField(["S256"])
    state = serializers.CharField(required=False, allow_blank=True, max_length=2000, trim_whitespace=False)
    resource = serializers.CharField(required=False)

    def validate_resource(self, value):
        if value.rstrip("/") != resource(self.context["request"]):
            raise serializers.ValidationError("这不是本站的地址")
        return value

    def validate(self, attrs):
        try:
            attrs["client"], uris = signing.loads(attrs["client_id"], salt=CLIENT_SALT)
        except signing.BadSignature:
            raise serializers.ValidationError("客户端没有登记") from None
        wanted = on_this_computer(attrs["redirect_uri"])
        if not wanted or wanted not in map(on_this_computer, uris):
            raise serializers.ValidationError("返回地址不对")
        return attrs


class FirstTokens(JsonResponse):
    """The mail goes out after the answer: a slow SMTP server must not make the client give up (as sign_in.LoginResponse)."""

    def __init__(self, key):
        super().__init__(keys.tokens(key), headers={"Cache-Control": "no-store"})
        self.key = key

    def close(self):
        try:
            if not self.closed:
                keys.announce(self.key)
        finally:
            super().close()


@csrf_exempt
@require_POST
def token(request):
    if not secure(request):
        return refuse("invalid_request", "请使用 HTTPS 地址")
    if request.content_type != "application/x-www-form-urlencoded":
        return refuse("invalid_request")
    form = {name: request.POST.get(name, "") for name in
            ("grant_type", "code", "client_id", "redirect_uri", "code_verifier", "refresh_token", "resource")}
    if form["resource"] and form["resource"].rstrip("/") != resource(request):
        return refuse("invalid_target")
    if form["grant_type"] == "authorization_code":
        if key := keys.redeem(form["code"], form["client_id"], form["redirect_uri"], form["code_verifier"]):
            return FirstTokens(key)
    elif form["grant_type"] == "refresh_token":
        if key := keys.renew(form["refresh_token"], form["client_id"]):
            return answer(keys.tokens(key))
    else:
        return refuse("unsupported_grant_type")
    return refuse("invalid_grant", "授权已失效，请重新登录")


@csrf_exempt
@require_POST
def revoke(request):
    keys.revoke(request.POST.get("token", ""))
    return HttpResponse(headers={"Cache-Control": "no-store"})  # also for a token that means nothing (RFC 7009)
