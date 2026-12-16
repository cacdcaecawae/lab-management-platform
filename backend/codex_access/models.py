import uuid

from django.db import models


class CodexGrant(models.Model):
    member = models.ForeignKey("accounts.User", on_delete=models.PROTECT)
    group = models.ForeignKey("accounts.ResearchGroup", on_delete=models.PROTECT)
    changed_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    monthly_tokens = models.PositiveBigIntegerField(default=0)  # zero pauses access
    identity = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    caller = models.CharField(max_length=128, blank=True)
    digest = models.CharField(max_length=64, unique=True, null=True, editable=False)
    policy = models.CharField(max_length=64, blank=True, editable=False)
    ticket_digest = models.CharField(max_length=64, null=True, unique=True, editable=False)
    ticket_until = models.DateTimeField(null=True)
    suffix = models.CharField(max_length=4, blank=True)
    issued_at = models.DateTimeField(null=True)
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("group", "member"), name="codex_grant_once")]

    @property
    def label(self):
        return f"Phase-{self.identity.hex}"
