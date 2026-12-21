"""View mixins shared by the members page and 系统管理 (system app)."""

from django.db import transaction
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from core import audit

from .devices import clear_others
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
        return Response(status=status.HTTP_204_NO_CONTENT)
