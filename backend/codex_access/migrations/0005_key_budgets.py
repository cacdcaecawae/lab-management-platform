from django.db import migrations, models


def pause_incompatible(apps, schema_editor):
    # An old release would interpret a weekly budget or a cent amount as monthly tokens.
    grants = apps.get_model("codex_access", "CodexGrant").objects.using(schema_editor.connection.alias)
    grants.exclude(quota_period="", sealed_key=None).update(
        quota_amount=0, digest=None, suffix="", ticket_digest=None, ticket_until=None,
        pending_amount=0, sync_pending=True,
    )


class Migration(migrations.Migration):
    dependencies = [("codex_access", "0004_handoff")]

    operations = [
        migrations.AlterField("codexgrant", "monthly_tokens", models.PositiveBigIntegerField(
            db_column="monthly_tokens", default=0,
        )),
        migrations.RenameField("codexgrant", "monthly_tokens", "quota_amount"),
        migrations.AlterField("codexgrant", "unconfirmed_tokens", models.PositiveBigIntegerField(
            db_column="unconfirmed_tokens", null=True,
        )),
        migrations.RenameField("codexgrant", "unconfirmed_tokens", "pending_amount"),
        migrations.AddField("codexgrant", "quota_period", models.CharField(blank=True, default="", max_length=5)),
        migrations.AddField("codexgrant", "sealed_key", models.TextField(editable=False, null=True)),
        migrations.RunPython(migrations.RunPython.noop, pause_incompatible),
    ]
