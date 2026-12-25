"""The member's side: agree to a client, see what is connected and end it."""
from urllib.parse import urlencode

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from accounts.devices import SecurityRate, SecurityView, browser_label, locked_account

from . import keys, oauth
from .models import AgentKey


class AgentView(SecurityView):
    def check_permissions(self, request):
        super().check_permissions(request)
        if not keys.allowed(request.user):
            raise NotFound("「MCP 服务」没有开放", code="module_disabled")


class Connections(AgentView):
    def get(self, request):
        rows = AgentKey.objects.filter(member=request.user, expires_at__gt=timezone.now())
        return Response(list(rows.order_by("-seen_at").values("id", "client", "system", "created_at", "seen_at")),
                        headers={"Cache-Control": "no-store"})


class Connection(AgentView):
    def delete(self, request, pk):
        get_object_or_404(AgentKey, pk=pk, member=request.user).delete()
        return Response(status=204)


class Authorize(AgentView):
    """Behind the page /authorize. Its query is what the client asked; the answer goes back through the browser."""

    def get_throttles(self):
        return [SecurityRate()] if self.request.method == "POST" else []

    def asked(self, request):
        if not oauth.secure(request):
            raise PermissionDenied("请使用 HTTPS 地址")
        asked = oauth.Asked(data=request.query_params, context={"request": request})
        asked.is_valid(raise_exception=True)
        return asked.validated_data

    def get(self, request):
        return Response({"client": self.asked(request)["client"]})

    def post(self, request):
        asked, back = self.asked(request), {}
        if isinstance(request.data, dict) and request.data.get("allow") is True:
            with transaction.atomic():
                back["code"] = keys.new_code(
                    locked_account(request), client_id=asked["client_id"], redirect_uri=asked["redirect_uri"],
                    challenge=asked["code_challenge"], client=asked["client"], system=browser_label(request).partition(" · ")[2])
        else:
            back["error"] = "access_denied"
        if "state" in asked:
            back["state"] = asked["state"]
        return Response({"redirect": f"{asked['redirect_uri']}?{urlencode({**back, 'iss': oauth.origin(request)})}"},
                        headers={"Cache-Control": "no-store"})
