from django.core.files.storage import default_storage
from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from core.files import stored_name


class Access(models.Model):
    # A grant belongs to the group at the time of issue. Changing groups must never move history or usage.
    group = models.ForeignKey("accounts.ResearchGroup", on_delete=models.PROTECT)
    member = models.ForeignKey("accounts.User", on_delete=models.PROTECT)
    enabled = models.BooleanField(default=False)
    monthly_requests = models.PositiveIntegerField(default=0)  # zero means no additional web limit
    changed_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "member"], name="ai_member_in_group")]


class Usage(models.Model):
    """No prompts, replies, file names or chat ids. Deleting a conversation leaves the ledger intact."""

    class State(models.TextChoices):
        RUNNING = "running"
        STOPPING = "stopping"
        DONE = "done"
        INTERRUPTED = "interrupted"
        FAILED = "failed"

    ACTIVE = (State.RUNNING, State.STOPPING)

    access = models.ForeignKey(Access, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    model = models.CharField(max_length=128)
    state = models.CharField(max_length=16, choices=State, default=State.RUNNING)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    input_tokens = models.PositiveBigIntegerField(null=True)
    cached_tokens = models.PositiveBigIntegerField(null=True)
    output_tokens = models.PositiveBigIntegerField(null=True)
    pictures = models.PositiveSmallIntegerField(default=0, db_default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["access", "request_id"], name="ai_once_per_request")]
        indexes = [
            models.Index(fields=["access", "created_at"]),
            models.Index(fields=["access"], name="ai_active_access", condition=models.Q(state__in=["running", "stopping"])),
        ]


class Conversation(models.Model):
    access = models.ForeignKey(Access, on_delete=models.PROTECT)
    title = models.CharField(max_length=100)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ["-updated_at", "-id"]


class Turn(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="turns")
    usage = models.OneToOneField(Usage, on_delete=models.PROTECT)
    question = models.TextField()
    effort = models.CharField(max_length=12)
    answer = models.TextField(blank=True)
    sources = models.JSONField(default=list)

    @property
    def input_files(self):
        ordered = [(item.position, item) for item in self.files.all() if not item.drawn]
        ordered.extend((link.position, link.file) for link in self.reused.all())
        return [file for _, file in sorted(ordered, key=lambda pair: pair[0])]

    @property
    def pictures(self):
        return [item for item in self.files.all() if item.drawn]

    class Meta:
        ordering = ["id"]


def upload_path(instance, name):
    return stored_name("ai", name)


class Attachment(models.Model):
    access = models.ForeignKey(Access, on_delete=models.PROTECT)
    turn = models.ForeignKey(Turn, on_delete=models.CASCADE, null=True, related_name="files")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    name = models.CharField(max_length=255)
    size = models.PositiveIntegerField()
    original = models.FileField(upload_to=upload_path)
    preview = models.FileField(upload_to=upload_path, blank=True)
    preview_size = models.PositiveIntegerField(null=True)
    position = models.PositiveSmallIntegerField(default=0)
    pages = models.PositiveSmallIntegerField(default=0)
    text = models.TextField(blank=True)
    truncated = models.BooleanField(default=False)
    drawn = models.BooleanField(default=False, db_default=False)  # by the model, as part of the answer

    class Meta:
        ordering = ["position", "id"]

    def queue_deletions(self):
        for field in (self.original, self.preview):
            if field:
                pending = PendingFileDeletion.objects.create(path=field.name)
                transaction.on_commit(pending.remove, robust=True)


class ReusedFile(models.Model):
    """An interrupted turn retains the original. A retry in the same chat only records its position."""
    turn = models.ForeignKey(Turn, on_delete=models.CASCADE, related_name="reused")
    file = models.ForeignKey(Attachment, on_delete=models.CASCADE)
    position = models.PositiveSmallIntegerField()


class PendingFileDeletion(models.Model):
    # Record the random path before commit so a crash or an unavailable NAS cannot lose it.
    path = models.CharField(max_length=100, primary_key=True)

    def remove(self):
        default_storage.delete(self.path)
        self.delete()


@receiver(post_delete, sender=Attachment)
def remove_files(sender, instance, **kwargs):
    instance.queue_deletions()
