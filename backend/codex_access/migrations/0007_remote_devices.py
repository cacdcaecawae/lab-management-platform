import uuid

from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


class Migration(migrations.Migration):
    dependencies = [("codex_access", "0006_remove_setup")]

    operations = [
        # Never promote a temporary pairing into a permanent computer authorization.
        migrations.DeleteModel(name="Handoff"),
        migrations.CreateModel(
            name="Handoff",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("member", models.ForeignKey(on_delete=models.CASCADE, to=settings.AUTH_USER_MODEL)),
                ("group", models.ForeignKey(on_delete=models.CASCADE, to="accounts.researchgroup")),
                ("label", models.CharField(max_length=32)),
                ("requested_at", models.DateTimeField(default=timezone.now)),
                ("challenge", models.CharField(editable=False, max_length=64, unique=True)),
                ("credential", models.CharField(editable=False, max_length=64, null=True, unique=True)),
                ("sealed_key", models.TextField(blank=True, editable=False)),
                ("seen_at", models.DateTimeField(null=True)),
                ("online", models.BooleanField(default=False)),
            ],
        ),
        migrations.CreateModel(
            name="DeviceTicket",
            fields=[
                ("device", models.ForeignKey(on_delete=models.CASCADE, to="codex_access.handoff")),
                ("digest", models.CharField(editable=False, max_length=64, primary_key=True, serialize=False)),
                ("expires_at", models.DateTimeField(db_index=True)),
            ],
        ),
    ]
