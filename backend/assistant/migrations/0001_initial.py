import assistant.models
import django.db.models.deletion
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
            name='Access',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('enabled', models.BooleanField(default=False)),
                ('monthly_requests', models.PositiveIntegerField(default=0)),
                ('changed_at', models.DateTimeField(auto_now=True)),
                ('changed_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('group', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='accounts.researchgroup')),
                ('member', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='Conversation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=100)),
                ('updated_at', models.DateTimeField(auto_now=True, db_index=True)),
                ('access', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='assistant.access')),
            ],
            options={
                'ordering': ['-updated_at', '-id'],
            },
        ),
        migrations.CreateModel(
            name='Turn',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('question', models.TextField()),
                ('effort', models.CharField(max_length=12)),
                ('answer', models.TextField(blank=True)),
                ('sources', models.JSONField(default=list)),
                ('conversation', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='turns', to='assistant.conversation')),
            ],
            options={
                'ordering': ['id'],
            },
        ),
        migrations.CreateModel(
            name='Attachment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('name', models.CharField(max_length=255)),
                ('size', models.PositiveIntegerField()),
                ('original', models.FileField(upload_to=assistant.models.upload_path)),
                ('preview', models.FileField(blank=True, upload_to=assistant.models.upload_path)),
                ('pages', models.PositiveSmallIntegerField(default=0)),
                ('text', models.TextField(blank=True)),
                ('truncated', models.BooleanField(default=False)),
                ('access', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='assistant.access')),
                ('turn', models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name='files', to='assistant.turn')),
            ],
        ),
        migrations.CreateModel(
            name='Usage',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('request_id', models.UUIDField()),
                ('model', models.CharField(max_length=128)),
                ('state', models.CharField(choices=[('running', 'Running'), ('done', 'Done'), ('interrupted', 'Interrupted'), ('failed', 'Failed')], default='running', max_length=16)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('input_tokens', models.PositiveBigIntegerField(null=True)),
                ('cached_tokens', models.PositiveBigIntegerField(null=True)),
                ('output_tokens', models.PositiveBigIntegerField(null=True)),
                ('access', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='assistant.access')),
            ],
        ),
        migrations.AddField(
            model_name='turn',
            name='usage',
            field=models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, to='assistant.usage'),
        ),
        migrations.AddConstraint(
            model_name='access',
            constraint=models.UniqueConstraint(fields=('group', 'member'), name='ai_member_in_group'),
        ),
        migrations.AddIndex(
            model_name='usage',
            index=models.Index(fields=['access', 'created_at'], name='assistant_u_access__d49f9f_idx'),
        ),
        migrations.AddConstraint(
            model_name='usage',
            constraint=models.UniqueConstraint(fields=('access', 'request_id'), name='ai_once_per_request'),
        ),
    ]
