from django.db import migrations, models


def pause_incompatible(apps, schema_editor):
    # An old release would interpret a weekly budget or a cent amount as monthly tokens.
    db = schema_editor.connection.alias
    grants = apps.get_model("codex_access", "CodexGrant").objects.using(db)
    grants.exclude(quota_period="", sealed_key=None).update(
        quota_amount=0, digest=None, suffix="", ticket_digest=None, ticket_until=None,
        pending_amount=0, sync_pending=True,
    )

    # Earlier versions unpack the whole JSON into Service and use web_key for member traffic.
    sites = apps.get_model("core", "ModuleSettings").objects.using(db)
    for site in sites.filter(ai__isnull=False):
        if "unified" not in site.ai:
            continue
        if site.ai.pop("unified"):
            site.ai.update(web_groups=[], codex_groups=[], handoff_groups=[], web_key="", monitor_model="", interval=0)
            site.next_probe_at = None
        site.ai.pop("group_models", None)
        sites.filter(pk=site.pk).update(ai=site.ai, next_probe_at=site.next_probe_at, revision=site.revision + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("codex_access", "0004_handoff"),
        ("core", "0005_modulesettings_ai_modulesettings_next_probe_at"),
    ]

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
