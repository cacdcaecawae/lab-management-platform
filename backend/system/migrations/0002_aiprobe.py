import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("system", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="AIProbe",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("started_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("model", models.CharField(max_length=128)),
                ("scheduled", models.BooleanField()),
                ("status", models.CharField(max_length=24)),
                ("latency_ms", models.PositiveIntegerField()),
            ],
        ),
    ]
