from django.db import models
from django.utils import timezone


class AIProbe(models.Model):
    started_at = models.DateTimeField(default=timezone.now)
    model = models.CharField(max_length=128)
    scheduled = models.BooleanField()
    status = models.CharField(max_length=24)
    latency_ms = models.PositiveIntegerField()


class ModelCheck(models.Model):
    """Which model ModelTrace takes a gateway account's answers for (系统管理 → AI 服务 → 模型核验)."""

    account = models.CharField(max_length=200)  # the gateway's own id, never the sign-in's address
    model = models.CharField(max_length=128)
    started_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=10, default="running")  # running, done, failed
    answered = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=24, blank=True)
    verdict = models.CharField(max_length=10, blank=True)  # same, diff, unsure
    top = models.JSONField(default=list)  # [[model, percent], ...]


class OpsRun(models.Model):
    """How a backup or restore drill on the server ended. Written by `manage.py record_ops_run`, called from
    scripts/backup.sh and scripts/restore-drill.sh; a job that could not record at all shows up as overdue."""

    class Kind(models.TextChoices):
        BACKUP = "backup", "备份"
        DRILL = "drill", "恢复演练"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    ok = models.BooleanField()
    finished_at = models.DateTimeField(default=timezone.now)
    snapshot = models.CharField(max_length=64, blank=True)
    detail = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-finished_at", "-id"]
