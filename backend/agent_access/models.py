from django.db import models

from accounts.models import ResearchGroup, User


class AgentKey(models.Model):
    """One AI client on one computer that acts as the member. Only the digest of the key is kept."""

    class Client(models.TextChoices):
        CODEX = "codex", "Codex"
        CLAUDE = "claude", "Claude Code"

    member = models.ForeignKey(User, on_delete=models.CASCADE, related_name="agent_keys")
    group = models.ForeignKey(ResearchGroup, on_delete=models.CASCADE, related_name="+")
    client = models.CharField(max_length=16, choices=Client.choices)
    computer = models.CharField(max_length=64)
    digest = models.CharField(max_length=64, unique=True)
    stamp = models.CharField(max_length=64)  # keys.stamp when the member confirmed the connection
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    seen_at = models.DateTimeField(null=True)

    class Meta:
        verbose_name = verbose_name_plural = "AI 接入"
        constraints = [
            models.UniqueConstraint(fields=["member", "client", "computer"], name="one_agent_key_per_client"),
        ]
