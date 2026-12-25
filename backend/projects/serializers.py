from django.db import IntegrityError, transaction
from rest_framework import serializers

from accounts.models import User
from accounts.serializers import UserBriefSerializer
from core.exceptions import Conflict
from core.permissions import scope_group

from .models import Project, ProjectFile, ProjectLog, Task


class ProjectBriefSerializer(serializers.ModelSerializer):
    """Embedded in other modules' records. See docs/api-contract.md."""

    class Meta:
        model = Project
        fields = ["id", "name"]


class ProjectLogSerializer(serializers.ModelSerializer):
    author = UserBriefSerializer(read_only=True)

    class Meta:
        model = ProjectLog
        fields = ["id", "date", "content", "author", "created_at"]


class ProjectFileSerializer(serializers.ModelSerializer):
    uploaded_by = UserBriefSerializer(read_only=True)
    url = serializers.SerializerMethodField()

    class Meta:
        model = ProjectFile
        fields = ["id", "name", "size", "uploaded_by", "url", "created_at"]

    def get_url(self, project_file):
        return f"/api/project-files/{project_file.id}/file/"


class GroupMemberField(serializers.PrimaryKeyRelatedField):
    """Accepts only active members of the requesting user's group."""

    def get_queryset(self):
        return scope_group(User.objects.filter(is_active=True), self.context["request"].user)


class AnyGroupMemberField(GroupMemberField):
    """Also former (inactive) members: for records that outlive membership, e.g. a graduate's achievements.
    Not applicants waiting for approval: they were never members."""

    def get_queryset(self):
        return scope_group(User.objects.filter(pending=False), self.context["request"].user)


class GroupProjectField(serializers.PrimaryKeyRelatedField):
    """A project id from the requesting user's research group."""

    def get_queryset(self):
        return scope_group(Project.objects.all(), self.context["request"].user)


class ProjectSerializer(serializers.ModelSerializer):
    leader = UserBriefSerializer(read_only=True)
    members = UserBriefSerializer(many=True, read_only=True)
    leader_id = GroupMemberField(source="leader", write_only=True)
    member_ids = AnyGroupMemberField(source="members", many=True, write_only=True, required=False)
    latest_log = serializers.SerializerMethodField()
    # Annotated by ProjectViewSet.get_queryset(); left out of the response to a create.
    overdue_tasks = serializers.IntegerField(read_only=True)

    class Meta:
        model = Project
        fields = [
            "id", "name", "leader", "members", "stage", "status", "description", "latest_log", "overdue_tasks",
            "created_at", "updated_at", "leader_id", "member_ids",
        ]

    def get_latest_log(self, project):
        # ProjectViewSet prefetches `latest_logs`; otherwise (e.g. right after create) query it.
        logs = project.latest_logs if hasattr(project, "latest_logs") else project.logs.all()[:1]
        return ProjectLogSerializer(logs[0]).data if logs else None

    def validate_name(self, value):
        same_name = scope_group(Project.objects.filter(name=value), self.context["request"].user)
        if self.instance:
            same_name = same_name.exclude(pk=self.instance.pk)
        if same_name.exists():
            raise Conflict("本组已有同名项目")
        return value

    def validate_member_ids(self, members):
        """A member who left stays on the project until removed, but nobody inactive joins one."""
        kept = self.instance.members.all() if self.instance else []
        if any(not m.is_active and m not in kept for m in members):
            raise serializers.ValidationError("不能添加已停用的成员")
        return members

    def save(self, **kwargs):
        try:
            with transaction.atomic():
                project = super().save(**kwargs)
                project.members.add(project.leader)
        except IntegrityError:  # a concurrent request created the same name after validate_name
            raise Conflict("本组已有同名项目")
        return project


class WorkbenchTaskSerializer(serializers.ModelSerializer):
    project = ProjectBriefSerializer(read_only=True)

    class Meta:
        model = Task
        fields = ["id", "title", "due_date", "status", "project"]
