import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0006_roles_and_identity'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CodexGrant',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('monthly_tokens', models.PositiveBigIntegerField(default=0)),
                ('identity', models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ('caller', models.CharField(blank=True, max_length=128)),
                ('digest', models.CharField(editable=False, max_length=64, null=True, unique=True)),
                ('policy', models.CharField(blank=True, editable=False, max_length=64)),
                ('ticket_digest', models.CharField(editable=False, max_length=64, null=True, unique=True)),
                ('ticket_until', models.DateTimeField(null=True)),
                ('suffix', models.CharField(blank=True, max_length=4)),
                ('issued_at', models.DateTimeField(null=True)),
                ('changed_at', models.DateTimeField(auto_now=True)),
                ('changed_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('group', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='accounts.researchgroup')),
                ('member', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('group', 'member'), name='codex_grant_once')],
            },
        ),
    ]
