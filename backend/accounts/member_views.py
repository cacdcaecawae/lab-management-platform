import secrets
import uuid
from hashlib import sha256
from pathlib import Path

from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from django.utils.http import content_disposition_header
from openpyxl import Workbook
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.filters import SearchFilter
from rest_framework.response import Response

from core import audit
from core.exceptions import Conflict
from core.export import append_row, xlsx_bytes
from core.files import download
from core.filters import Ordering
from core.params import plain_int
from core.permissions import IsApprover, IsManager, is_supervisor, scope_group

from .member_serializers import STATUSES, IdsSerializer, MemberCreateSerializer, MemberSerializer, PendingMemberSerializer
from .mixins import ManagedAccountMixin
from .models import ResearchGroup, User, this_monday

SIGNUP_ACTIONS = ("pending", "approve", "reject", "signup")
STATUS_LOOKUPS = {
    "active": {"is_active": True}, "graduated": {"is_active": False, "graduated": True},
    "disabled": {"is_active": False, "graduated": False},
}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def signup_version(group):
    # Compare the state the manager saw without sending a working signup code back on writes.
    return sha256(f"{group.pk}:{group.signup_code}".encode()).hexdigest()


class MemberViewSet(
    ManagedAccountMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """No delete: members leave the group with is_active=false."""

    http_method_names = ["get", "post", "patch", "head", "options"]
    serializer_class = MemberSerializer
    filter_backends = [SearchFilter, Ordering]
    ordering_fields = ["name", "enrollment_year"]

    @property
    def search_fields(self):
        # Students never see usernames, so they must not be able to probe them through search either.
        if self.request.user.is_supervisor:
            return ["name", "username", "research_direction"]
        return ["name", "research_direction"]

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "reset_password", "disable_two_factor", *SIGNUP_ACTIONS):
            return [*super().get_permissions(), IsManager()]
        if self.action == "manager":
            return [*super().get_permissions(), IsApprover()]
        return super().get_permissions()

    def get_serializer_class(self):
        if self.action == "create":
            return MemberCreateSerializer
        return MemberSerializer

    def get_queryset(self):
        # Applicants are not members yet: only the approval actions see them.
        pending = self.action in SIGNUP_ACTIONS
        members = scope_group(User.objects.filter(pending=pending).order_by("id"), self.request.user)
        if self.action in ("update", "partial_update", "reset_password", "disable_two_factor"):
            # Managers handle plain accounts (学生, 其他) and their own profile. Advisors, other managers, approvers and ops
            # are managed in 系统管理: otherwise a manager could take one over (e.g. to pass the final approval).
            plain = Q(is_manager=False, is_approver=False) & ~Q(role=User.Role.ADVISOR)
            members = members.filter(plain | Q(pk=self.request.user.pk), is_superuser=False, is_staff=False)
        if self.action == "manager":
            members = members.filter(is_superuser=False, is_staff=False)  # any member's 管理员 tag, never ops
        if self.action in ("update", "partial_update", "manager", "reset_password", "disable_two_factor"):
            return members.select_for_update()
        if self.action not in ("list", "export"):  # list filters must not turn detail URLs into 404s
            return members
        params = self.request.query_params
        choices = {"role": User.Role.values, "identity": User.Identity.values}
        for name, values in choices.items():
            if params.get(name):
                members = members.filter(**{name: params[name]}) if params[name] in values else members.none()
        if params.get("flag"):  # 管理员 / 终审人
            members = members.filter(**{f"is_{params['flag']}": True}) if params["flag"] in ("manager", "approver") else members.none()
        if params.get("tag"):
            members = members.filter(tags__contains=[params["tag"]]) if "\x00" not in params["tag"] else members.none()
        if params.get("year"):
            year = plain_int(params["year"], 4)
            members = members.filter(enrollment_year=year) if year else members.none()
        if params.get("status"):
            lookups = STATUS_LOOKUPS.get(params["status"])
            members = members.filter(**lookups) if lookups else members.none()
        if params.get("is_active"):
            members = members.filter(is_active=serializers.BooleanField().to_internal_value(params["is_active"]))
        return members

    @action(detail=True, methods=["get"])
    def avatar(self, request, pk=None):
        picture = self.get_object().avatar
        if not picture:
            raise NotFound()
        response = download(picture, Path(picture.name).name)
        # A shared browser can switch accounts. Recheck group membership on every request.
        response["Cache-Control"] = "private, no-store"
        return response

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def manager(self, request, pk=None):
        """The 终审人 gives the 管理员 tag to an account of the group, or takes it back."""
        on = serializers.BooleanField().run_validation(request.data.get("is_manager"))
        member = self.get_object()
        if member.is_manager != on:
            member.is_manager = on
            member.save(update_fields=["is_manager"])
            audit.record(request.user, "account", target=member, before={"管理员": audit.flag(not on)},
                         after={"管理员": audit.flag(on)})
        return Response(MemberSerializer(member, context=self.get_serializer_context()).data)

    @action(detail=False)
    def export(self, request):
        """花名册: the filtered list as .xlsx. It holds login names and contact details: advisors and managers only."""
        if not is_supervisor(request.user):
            raise PermissionDenied("仅导师或管理员可以导出花名册")
        book = Workbook()
        sheet = book.active
        sheet.title = "花名册"
        sheet.append(["姓名", "学号 / 工号", "基础角色", "管理员", "终审人", "身份", "入学年份", "状态", "词条", "邮箱", "电话", "研究方向"])
        for m in self.filter_queryset(self.get_queryset()):
            append_row(sheet, [
                m.name, m.username, m.get_role_display(), "是" if m.is_manager else "", "是" if m.is_approver else "",
                m.get_identity_display(), f"{m.enrollment_year}级" if m.enrollment_year else "", STATUSES[m.member_status],
                "、".join(m.tags), m.email, m.phone, m.research_direction,
            ])
        response = HttpResponse(xlsx_bytes(book), content_type=XLSX)
        stamp = timezone.localdate().strftime("%Y%m%d")
        response["Content-Disposition"] = content_disposition_header(as_attachment=True, filename=f"花名册-{stamp}.xlsx")
        return response

    @action(detail=False)
    def pending(self, request):
        """Applications waiting for this group's managers (at most PENDING_LIMIT, so not paged)."""
        return Response(PendingMemberSerializer(self.get_queryset(), many=True).data)

    def chosen(self, request):
        ids = IdsSerializer(data=request.data)
        ids.is_valid(raise_exception=True)
        return self.get_queryset().filter(pk__in=ids.validated_data["ids"])  # IDs outside the group's applicants: ignored

    @transaction.atomic
    def review(self, request, approve):
        # A concurrent decision either lands first (the row no longer matches) or waits.
        members = list(self.chosen(request).select_for_update())
        batch = uuid.uuid4() if len(members) > 1 else None
        for member in members:
            audit.record(request.user, "approve" if approve else "reject", target=member, batch=batch,
                         before={"状态": "待审核"}, after={"状态": "在籍" if approve else "已拒绝"})
        selected = User.objects.filter(pk__in=[m.pk for m in members])
        if approve:
            selected.update(is_active=True, pending=False, reports_since=this_monday())
        else:
            selected.delete()
        return Response({"count": len(members)})

    @action(detail=False, methods=["post"])
    def approve(self, request):
        return self.review(request, True)

    @action(detail=False, methods=["post"])
    def reject(self, request):
        return self.review(request, False)

    @action(detail=False, methods=["get", "post"])
    def signup(self, request):
        """The group's registration link: GET reads it; POST {open: true} makes a new one, {open: false} turns it off."""
        if request.method == "POST":
            enabled = serializers.BooleanField().run_validation(request.data.get("open"))
            with transaction.atomic():
                group = ResearchGroup.objects.select_for_update().get(pk=request.user.group_id)
                if "version_seen" in request.data and request.data["version_seen"] != signup_version(group):
                    raise Conflict("注册链接已变更，请核对最新状态后再操作", code="signup_link_changed")
                was_open = bool(group.signup_code)
                group.signup_code = secrets.token_urlsafe(9) if enabled else ""
                group.save(update_fields=["signup_code"])
                if was_open != enabled or enabled:
                    audit.record(request.user, "signup", group=group, before={"开放": audit.flag(was_open)},
                                 after={"开放": audit.flag(enabled)}, modified=["链接"] if was_open and enabled else [])
        else:
            group = request.user.group
        return Response({"code": group.signup_code, "version": signup_version(group)})
