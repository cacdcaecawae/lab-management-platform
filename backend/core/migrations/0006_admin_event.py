from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0005_modulesettings_ai_modulesettings_next_probe_at'),
    ]

    operations = [
        migrations.CreateModel(
            name='AdminEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('actor_id', models.PositiveBigIntegerField()),
                ('actor', models.CharField(max_length=50)),
                ('group_id', models.PositiveBigIntegerField(null=True)),
                ('group', models.CharField(blank=True, max_length=100)),
                ('target_id', models.PositiveBigIntegerField(null=True)),
                ('target', models.CharField(blank=True, max_length=50)),
                ('action', models.CharField(max_length=32)),
                ('outcome', models.CharField(max_length=12)),
                ('batch', models.CharField(blank=True, max_length=24)),
                ('changes', models.JSONField()),
            ],
            options={
                'ordering': ('-at', '-pk'),
                'indexes': [models.Index(fields=['group_id', '-at'], name='admin_event_by_group')],
            },
        ),
    ]
