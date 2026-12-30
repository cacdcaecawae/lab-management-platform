"""Files go between the site and the member's computer by curl, never through a tool's answer. The token stands in the
header, so no access log holds it, and it ends with the key that asked for it."""
import re
from io import BytesIO

from django.core.handlers.wsgi import WSGIRequest
from django.http import HttpResponse, JsonResponse
from django.urls import resolve
from django.views.decorators.http import require_GET
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from core.exceptions import Conflict
from core.files import download

from . import keys
from .models import SkillVersion
from .oauth import origin
from .registry import Refused, Site

GONE = "链接已失效，请重新向 Phase 工具要一次"


def safe_name(name):
    """A member chose it, and it becomes a file on somebody else's computer."""
    return re.sub(r"[^\w .()（）【】-]", "_", name).strip(" .")[-60:] or "未命名"  # curl on Windows gives up the whole batch near 259 bytes


def curl(folder, steps):
    """The same steps for both shells. Git Bash's own curl cannot write a Chinese name from a config file and sends it as
    GBK in an upload, so on Windows the system's curl is named."""
    bash, powershell = ('"$CURL" ' + " && \"$CURL\" ".join(steps)), " ; if ($?) { & $curl " + " } ; if ($?) { & $curl ".join(steps) + " }"
    return {
        "bash": f'CURL="$SYSTEMROOT/System32/curl.exe"; [ -x "$CURL" ] || CURL=curl; mkdir -p "{folder}" && cd "{folder}" && {bash}',
        "powershell": f'$curl = "$env:SystemRoot\\System32\\curl.exe"; New-Item -ItemType Directory -Force "{folder}" | Out-Null ; '
                      f'Set-Location "{folder}"{powershell}',
    }


def as_member(request, user, path):
    """The existing download view, asked as the member; its answer is passed on as it is."""
    environ = {k: v for k, v in request.META.items() if k not in ("HTTP_COOKIE", "HTTP_AUTHORIZATION")}
    environ.update({"REQUEST_METHOD": "GET", "PATH_INFO": path, "QUERY_STRING": "", "CONTENT_LENGTH": "0", "wsgi.input": BytesIO()})
    inner = WSGIRequest(environ)
    inner.user = inner._force_auth_user = user
    match = resolve(path)
    return match.func(inner, *match.args, **match.kwargs)


def gone():
    return JsonResponse({"code": "not_found", "message": GONE}, status=404)


@require_GET
def week(request):
    """A curl config for the packages of one week: one after another, under the name the student gave it,
    with the student's own name in front when that is missing."""
    found = keys.signed(request, "packages")
    if not found:
        return gone()
    key, target = found
    try:
        reports = Site(request, key).get("/api/reports/digest/", week_start=target["week"])["reports"]
    except Refused:
        return gone()
    lines = ["silent", "show-error", "fail", f'header = "Authorization: Bearer {keys.bearer(request)}"',
             r'write-out = "%{http_code} %{size_download}\n"']
    taken = set()
    for package, owner in ((r["package"], safe_name(r["owner"]["name"])) for r in reports):
        if not package or package["id"] not in target["ids"] or not package["available"]:
            continue
        name = safe_name(package["name"])
        if not name.lower().endswith((".zip", ".7z", ".rar")):
            name += ".zip"
        if owner not in name:
            name = f"{owner}_{name}"
        if name.lower() in taken:
            name = f"{package['id']}_{name}"
        taken.add(name.lower())
        lines += [f'url = "{origin(request)}/api/agent/files/packages/{package["id"]}/"', f'output = "{name}"']
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-store"})


@require_GET
def package(request, pk):
    found = keys.signed(request, "packages")
    if not found or pk not in found[1]["ids"]:
        return gone()
    return as_member(request, found[0].member, f"/api/report-packages/{pk}/package/")


@require_GET
def template(request):
    found = keys.signed(request, "template")
    return as_member(request, found[0].member, "/api/reports/template/") if found else gone()


@require_GET
def skill(request):
    found = keys.signed(request, "skill")
    version = found and SkillVersion.objects.filter(pk=found[1]["version"], skill__group_id=found[0].group_id).first()
    return download(version.file, "skill.tar.gz") if version else gone()


def current_package(site, week_start):
    """The id of the package handed in for that week, or None."""
    rows = site.get("/api/reports/", owner=site.user.pk, week_start=week_start)["results"]
    return rows[0]["package"]["id"] if rows and rows[0]["package"] else None


class HandIn(APIView):
    """The student's package. The token names the week and the package this one replaces, so it works once."""

    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [MultiPartParser]

    def post(self, request):
        found = keys.signed(request, "hand_in")
        if not found:
            raise NotFound(GONE)
        key, target = found
        try:
            current = current_package(Site(request._request, key), target["week"])
        except Refused:
            raise NotFound(GONE) from None
        if current != target["replaces"]:  # before the body is read
            raise Conflict("这一周的压缩包刚有变化，请重新查看后再交", code="replaced")
        if request.data.get("week_start") != target["week"]:
            raise ValidationError({"week_start": ["和链接里的周次不一致"]})
        # The same request goes on: the parsed form is kept on it, and the change history takes the author from it.
        inner = request._request
        inner.user = inner._force_auth_user = key.member
        response = resolve("/api/reports/package/").func(inner)
        return HttpResponse("已提交\n", content_type="text/plain; charset=utf-8") if response.status_code == 201 else response
