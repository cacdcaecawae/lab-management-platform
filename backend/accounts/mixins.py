"""View mixins shared by the members page and 系统管理 (system app)."""

from django.db import transaction
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from core import audit

from . import two_factor
from .devices import SecurityRate, clear_others, locked_account
from .member_serializers import STATUSES, PasswordResetSerializer


def permissions(user):
    return {"基础角色": user.get_role_display(), "管理员": audit.flag(user.is_manager),
            "终审人": audit.flag(user.is_approver), "状态": "待审核" if user.pending else STATUSES[user.member_status]}


class ManagedAccountMixin:
    @transaction.atomic
    def perform_create(self, serializer):
        user = serializer.save()
        audit.record(self.request.user, "create", target=user, after=permissions(user))

    @transaction.atomic
    def update(self, *args, **kwargs):
        # The scoped queryset locks the member before validation, so the log uses the values actually replaced.
        return super().update(*args, **kwargs)

    def perform_update(self, serializer):
        before = permissions(serializer.instance)
        username = serializer.instance.username
        active = serializer.instance.is_active
        user = serializer.save()
        if active and not user.is_active:
            clear_others(user)
        after = permissions(user)
        if before != after or username != user.username:
            audit.record(self.request.user, "account", target=user, before=before, after=after,
                         modified=["登录名"] if username != user.username else [])

    @action(detail=True, methods=["post"], url_path="reset-password")
    @transaction.atomic
    def reset_password(self, request, pk=None):
        serializer = PasswordResetSerializer(self.get_object(), data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        clear_others(user)
        audit.record(request.user, "password", target=user)
        two_factor.notify(user, "密码已重置", "管理员已重置您的登录密码。")
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], url_path="disable-two-factor", throttle_classes=[SecurityRate])
    @transaction.atomic
    def disable_two_factor(self, request, pk=None):
        actor = locked_account(request)
        if (actor.is_superuser != request.user.is_superuser or actor.is_manager != request.user.is_manager
                or actor.group_id != request.user.group_id):
            raise PermissionDenied("操作权限已变化，请刷新页面")
        user = self.get_object()
        if user.pk == actor.pk or user.is_staff or user.is_superuser:
            raise PermissionDenied("无法在这里关闭此账号的二次验证")
        if not isinstance(request.data, dict) or request.data.get("identity_checked") is not True:
            raise ValidationError("请先核实账号归属")
        two_factor.check_owner(actor, request.data.get("password"), request.data.get("code"))
        two_factor.disable(user, actor=actor)
        return Response(status=status.HTTP_204_NO_CONTENT)
