from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0004_module_settings"),
    ]

    operations = [
        migrations.AddField(
            model_name="modulesettings",
            name="ai",
            field=models.JSONField(editable=False, null=True),
        ),
        migrations.AddField(
            model_name="modulesettings",
            name="next_probe_at",
            field=models.DateTimeField(editable=False, null=True),
        ),
    ]
