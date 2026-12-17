import uuid

from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from core import ai_service, modules


class CodexGrant(models.Model):
    member = models.ForeignKey("accounts.User", on_delete=models.PROTECT)
    group = models.ForeignKey("accounts.ResearchGroup", on_delete=models.PROTECT)
    changed_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    # Keep the on-disk column names for restore.sh and pre-upgrade snapshots.
    quota_amount = models.PositiveBigIntegerField(db_column="monthly_tokens", default=0)  # tokens or US cents
    quota_period = models.CharField(max_length=5, blank=True, default="")  # empty only for legacy token limits
    sync_pending = models.BooleanField(default=False)
    # Positive = outstanding quota, zero = a key change or restore requires confirmation.
    pending_amount = models.PositiveBigIntegerField(db_column="unconfirmed_tokens", null=True)
    reset_at = models.DateTimeField(null=True)
    identity = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    caller = models.CharField(max_length=128, blank=True)
    # Null until the group explicitly approves a shared budget. A blank grant needs provisioning.
    sealed_key = models.TextField(null=True, editable=False)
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


class Handoff(models.Model):
    """One foreground connection. Only the two clients have the key for its packets."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    grant = models.ForeignKey(CodexGrant, on_delete=models.CASCADE)
    key_issued_at = models.DateTimeField()
    label = models.CharField(max_length=32)
    credential = models.CharField(max_length=64, editable=False)
    expires_at = models.DateTimeField(db_index=True)
    seen_at = models.DateTimeField(null=True)
    snapshot = models.TextField(blank=True)
    pending = models.TextField(blank=True)
    pending_until = models.DateTimeField(null=True)


@receiver(ai_service.service_changed)
def end_old_connections(sender, previous, service, **kwargs):
    tickets = CodexGrant.objects.exclude(ticket_digest=None)
    connections = Handoff.objects.all()
    unchanged = (previous.codex_url, previous.codex_models, previous.pool, previous.unified) == (
        service.codex_url, service.codex_models, service.pool, service.unified)
    if unchanged:
        tickets = tickets.exclude(group_id__in=service.codex_groups)
        connections = connections.exclude(grant__group_id__in=service.handoff_groups)
    tickets.update(ticket_digest=None, ticket_until=None)
    connections.delete()
    if service.unified:
        grants = CodexGrant.objects.all()
        if unchanged:
            changed = [g for g in service.group_models.keys() | previous.group_models.keys()
                       if set(service.allowed_models(g)) != set(previous.allowed_models(g))]
            grants = grants.filter(group_id__in=changed)
        Handoff.objects.filter(grant__in=grants).delete()
        grants.update(digest=None, suffix="", ticket_digest=None, ticket_until=None, changed_at=timezone.now())
        grants.exclude(sealed_key=None).update(sealed_key="")


@receiver(post_save, sender="core.ModuleSettings")
def end_sharing(sender, instance, raw, created, **kwargs):
    if raw or (created and instance.enabled is None):
        return
    selected = modules.defaults() if instance.enabled is None else instance.enabled
    if "codex" not in selected:
        CodexGrant.objects.exclude(ticket_digest=None).update(ticket_digest=None, ticket_until=None)
    if "handoff" not in selected:
        Handoff.objects.all().delete()


@receiver(post_save, sender="accounts.User")
def invalidate_credentials(sender, instance, created, raw, update_fields, **kwargs):
    if created or raw or (update_fields and not {"is_active", "group", "group_id", "must_change_password"} & update_fields):
        return
    grants = CodexGrant.objects.filter(member_id=instance.pk)
    if instance.is_active and not instance.must_change_password:
        grants = grants.exclude(group_id=instance.group_id)
    grants.update(digest=None, suffix="", ticket_digest=None, ticket_until=None, changed_at=timezone.now())
