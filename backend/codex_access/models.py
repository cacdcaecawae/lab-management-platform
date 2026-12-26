import uuid

from django.db import models, transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from core import ai_service, modules


class CodexGrant(models.Model):
    member = models.ForeignKey("accounts.User", on_delete=models.PROTECT)
    group = models.ForeignKey("accounts.ResearchGroup", on_delete=models.PROTECT)
    changed_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    # Keep the on-disk column names for restore.sh and pre-upgrade snapshots.
    quota_amount = models.PositiveBigIntegerField(db_column="monthly_tokens", default=0)  # US cents when a period is set
    quota_period = models.CharField(max_length=5, blank=True, default="")  # empty only for legacy token limits
    sync_pending = models.BooleanField(default=False)
    # Positive = outstanding quota, zero = a key change or restore requires confirmation.
    pending_amount = models.PositiveBigIntegerField(db_column="unconfirmed_tokens", null=True)
    # Only the first automatic grant can resume. Other pending writes require the original offline check.
    first_use = models.CharField(max_length=12, blank=True)
    reset_at = models.DateTimeField(null=True)
    # A lost reset response must not authorize a second write against the same window.
    pending_reset_start = models.DateTimeField(null=True)
    identity = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    caller = models.CharField(max_length=128, blank=True)
    # Null keeps legacy grants on hold. A blank grant needs provisioning.
    sealed_key = models.TextField(null=True, editable=False)
    digest = models.CharField(max_length=64, unique=True, null=True, editable=False)
    policy = models.CharField(max_length=64, blank=True, editable=False)
    suffix = models.CharField(max_length=4, blank=True)
    issued_at = models.DateTimeField(null=True)
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("group", "member"), name="codex_grant_once")]

    @property
    def label(self):
        return f"Phase-{self.identity.hex}"


class Handoff(models.Model):
    """A personal device. Never store conversation state or actions here."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    member = models.ForeignKey("accounts.User", on_delete=models.CASCADE)
    group = models.ForeignKey("accounts.ResearchGroup", on_delete=models.CASCADE)
    label = models.CharField(max_length=32)
    requested_at = models.DateTimeField(default=timezone.now)
    challenge = models.CharField(max_length=64, unique=True, editable=False)
    credential = models.CharField(max_length=64, unique=True, null=True, editable=False)
    sealed_key = models.TextField(blank=True, editable=False)
    seen_at = models.DateTimeField(null=True)
    online = models.BooleanField(default=False)


class DeviceTicket(models.Model):
    device = models.ForeignKey(Handoff, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, primary_key=True, editable=False)
    expires_at = models.DateTimeField(db_index=True)


@transaction.atomic
def revoke_devices(devices):
    # Wait for any ticket issuance before Django collects dependent rows for deletion.
    ids = list(devices.order_by("pk").select_for_update().values_list("pk", flat=True))
    Handoff.objects.filter(pk__in=ids).delete()
    return bool(ids)


@receiver(ai_service.service_changed)
def end_old_connections(sender, previous, service, **kwargs):
    revoke_devices(Handoff.objects.exclude(group_id__in=service.handoff_groups))
    if not previous.managed or (previous.url, previous.pool) != (service.url, service.pool):
        grants = CodexGrant.objects.all()
        grants.update(digest=None, suffix="", first_use="", changed_at=timezone.now())
        grants.exclude(sealed_key=None).update(sealed_key="")


@receiver(post_save, sender="core.ModuleSettings")
def end_sharing(sender, instance, raw, created, **kwargs):
    if raw or (created and instance.enabled is None):
        return
    selected = modules.defaults() if instance.enabled is None else instance.enabled
    if "handoff" not in selected:
        revoke_devices(Handoff.objects.all())


@receiver(post_save, sender="accounts.User")
def invalidate_credentials(sender, instance, created, raw, update_fields, **kwargs):
    if created or raw or (update_fields and not {"is_active", "group", "group_id", "must_change_password"} & update_fields):
        return
    grants = CodexGrant.objects.filter(member_id=instance.pk)
    devices = Handoff.objects.filter(member_id=instance.pk)
    if instance.is_active and not instance.must_change_password:
        grants = grants.exclude(group_id=instance.group_id)
        devices = devices.exclude(group_id=instance.group_id)
    grants.update(digest=None, suffix="", first_use="", changed_at=timezone.now())
    revoke_devices(devices)
