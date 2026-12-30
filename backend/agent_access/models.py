import uuid

from django.db import models
from django.utils import timezone

from accounts.models import ResearchGroup, User
from core.files import stored_name


def skill_upload_to(instance, filename):
    return stored_name("skills", filename)


class AgentKey(models.Model):
    """One AI client that a member let act as them. It holds no token: keys.py signs them with this random id inside."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    member = models.ForeignKey(User, on_delete=models.CASCADE, related_name="agent_keys")
    group = models.ForeignKey(ResearchGroup, on_delete=models.CASCADE, related_name="+")
    client = models.CharField(max_length=64)  # as it named itself: Codex, Claude Code
    system = models.CharField(max_length=16, blank=True)  # of the browser that agreed: Windows
    registration = models.CharField(max_length=64)  # digest of its client_id
    stamp = models.CharField(max_length=64)  # keys.stamp when the member agreed
    # Every renewal is one turn. The refresh token of the turn before still works until old_until.
    turn = models.PositiveIntegerField(default=0)
    old_until = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    seen_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()

    class Meta:
        verbose_name = verbose_name_plural = "MCP 服务"


class Skill(models.Model):
    """One way of working the group shares (skills.py). Its newest version is the one in use."""

    group = models.ForeignKey(ResearchGroup, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=64)

    class Meta:
        verbose_name = verbose_name_plural = "组内 skill"
        constraints = [models.UniqueConstraint(fields=["group", "name"], name="uniq_group_skill")]


class SkillVersion(models.Model):
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    description = models.CharField(max_length=1024)
    text = models.TextField()  # SKILL.md without its header
    files = models.JSONField(default=list)  # [{name, size}] beside SKILL.md
    file = models.FileField(upload_to=skill_upload_to)  # all of it as .tar.gz
    size = models.PositiveIntegerField()
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = verbose_name_plural = "组内 skill 版本"
        ordering = ["-number"]
        constraints = [models.UniqueConstraint(fields=["skill", "number"], name="uniq_skill_version")]
