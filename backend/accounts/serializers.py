from pathlib import Path

from django.conf import settings
from django.contrib.auth import password_validation
from rest_framework import serializers

from core import mail, modules
from core.models import SiteSettings

from .member_serializers import YEAR_RANGE, AccountEmailMixin, identity_error
from .models import User


class UserBriefSerializer(serializers.ModelSerializer):
    """{id, name} — the standard way to embed a user in other resources."""

    name = serializers.CharField(source="display_name", read_only=True)

    class Meta:
        model = User
        fields = ["id", "name"]


class MemberOptionSerializer(UserBriefSerializer):
    # A selector must never fall back to the login name for a member without a display name.
    name = serializers.SerializerMethodField()

    def get_name(self, member):
        return member.name.strip() or f"成员 {member.pk}"


class EmailCodeSerializer(serializers.Serializer):
    """The address a registration code is mailed to."""

    email = serializers.EmailField(max_length=254)


class MeSerializer(AccountEmailMixin, serializers.ModelSerializer):
    group = serializers.SerializerMethodField()
    is_supervisor = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = [
            "id", "username", "name", "role", "is_manager", "is_approver", "is_supervisor", "is_superuser", "group",
            "email", "phone", "wechat", "research_direction", "identity", "enrollment_year", "must_change_password",
            "avatar_url",
        ]
        # PATCH /api/auth/me/ (个人信息): the person keeps their own contact details, research direction, identity and
        # year up to date. Name, login name and role are set by managers / ops; a renamed account could pass as
        # someone else.
        read_only_fields = ["username", "name", "role", "is_manager", "is_approver", "is_superuser", "must_change_password"]
        extra_kwargs = {"enrollment_year": YEAR_RANGE}

    avatar_url = serializers.SerializerMethodField()

    def validate_identity(self, value):
        if error := identity_error(self.instance.role, value):
            raise serializers.ValidationError(error)
        return value

    def to_representation(self, user):
        result = super().to_representation(user)
        selected = modules.selection() if user.group_id else []
        keys = modules.for_group(user.group_id, selected)
        mode = "off"
        if "ai" in keys:
            if selected is None:
                mode = settings.PHASE_AI_MODE if settings.PHASE_AI_MODE in {"ai", "ai-reports"} else "full"
            elif keys - modules.AI - {"reports"}:
                mode = "full"
            else:
                mode = "ai-reports" if "reports" in keys else "ai"
        result.update(modules=sorted(keys), ai_mode=mode, codex_enabled="codex" in keys, notice=SiteSettings.notice())
        result.update(needs_email=not user.email_verified_at and mail.enabled(), two_factor_enabled=user.two_factor_enabled)
        return result

    def get_group(self, user):
        return {"id": user.group_id, "name": user.group.name} if user.group_id else None

    def get_avatar_url(self, user):
        # Every upload gets a new storage name, so ?v= makes the browser fetch the new picture.
        return f"/api/auth/me/avatar/?v={Path(user.avatar.name).stem}" if user.avatar else None

    def update(self, user, validated_data):
        # Only the fields sent: the row was loaded when the request came in, and a picture uploaded meanwhile must
        # survive (a full save would write the old picture's name back).
        for field, value in validated_data.items():
            setattr(user, field, value)
        user.save(update_fields=list(validated_data))
        user.refresh_from_db(fields=["avatar"])
        return user


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(trim_whitespace=False)


class PasswordChangeSerializer(serializers.Serializer):
    old_password = serializers.CharField(trim_whitespace=False)
    new_password = serializers.CharField(trim_whitespace=False)

    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("原密码不正确")
        return value

    def validate(self, attrs):
        if attrs["old_password"] == attrs["new_password"]:
            raise serializers.ValidationError({"new_password": ["新密码不能与原密码相同"]})
        password_validation.validate_password(attrs["new_password"], self.context["request"].user)
        return attrs
