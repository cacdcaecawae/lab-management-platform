import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Clients now get their tokens from the browser. The keys of v0.7.0 end here: those members agree once more."""

    dependencies = [
        ('accounts', '0009_reports_since'),
        ('agent_access', '0001_initial'),
    ]

    operations = [
        migrations.DeleteModel(name='AgentKey'),
        migrations.CreateModel(
            name='AgentKey',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('client', models.CharField(max_length=64)),
                ('system', models.CharField(blank=True, max_length=16)),
                ('registration', models.CharField(max_length=64)),
                ('stamp', models.CharField(max_length=64)),
                ('turn', models.PositiveIntegerField(default=0)),
                ('old_until', models.DateTimeField(null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('seen_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('expires_at', models.DateTimeField()),
                ('group', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='accounts.researchgroup')),
                ('member', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='agent_keys', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'MCP 服务',
                'verbose_name_plural': 'MCP 服务',
            },
        ),
    ]
